// c360_silver.customer_identity_map
// One row per CRM source record mapped to a canonical master_customer_id by a deterministic
// waterfall: loyalty_id > normalized email > normalized 10-digit phone > guest-to-guest links.
//
// Guardrails
//   * Junk placeholders (noemail@..., 0000000000, 5555555555 ...) are nulled before matching.
//   * A key that maps to 2+ anchors (household phone, shared email) blocks the merge and sets
//     is_ambiguous for stewardship. One hop only: precision over recall.
//   * master_customer_id = 'MC_' + 16 hex chars of SHA-256(anchor key). The anchor key itself
//     can contain an email or phone, so only its type is published (PII minimization).
//
// SQL avoids backslashes on purpose (JS template literal): POSIX classes such as [[:space:]].

const vars = (dataform.projectConfig && dataform.projectConfig.vars) || {};
const col = (description, tagVar) =>
  vars[tagVar] ? { description, bigqueryPolicyTags: [vars[tagVar]] } : { description };

publish("customer_identity_map", {
  type: "table",
  tags: ["core"],
  schema: "c360_silver",
  description: "CRM source record -> master_customer_id (deterministic waterfall: loyalty_id > email > phone)",
  bigquery: { clusterBy: ["master_customer_id"] },
  columns: {
    master_customer_id: col("Canonical customer ID: hash of the anchor key"),
    source_customer_id: col("CRM record ID (bronze crm_customers.customer_id)"),
    match_rule: col("Waterfall tier that linked this record"),
    anchor_type: col("L=loyalty, E=email, P=phone, S=singleton"),
    email_norm: col("Lowercased, trimmed, validated email; junk placeholders nulled", "pii_email_tag"),
    phone_norm: col("10-digit NANP phone; junk placeholders nulled", "pii_phone_tag"),
    is_ambiguous: col("Key mapped to 2+ anchors; record intentionally not merged"),
  },
  assertions: {
    uniqueKey: ["source_customer_id"],
    nonNull: ["master_customer_id", "source_customer_id", "match_rule", "anchor_type"],
    rowConditions: [
      "match_rule IN ('LOYALTY_ID','EMAIL','PHONE','GUEST_EMAIL','GUEST_PHONE_TO_EMAIL','GUEST_PHONE','UNMATCHED')",
      "cluster_size BETWEEN 1 AND 10",
    ],
  },
}).query((ctx) => `
WITH
src AS (
  SELECT
    customer_id AS source_customer_id,
    source_system,
    NULLIF(UPPER(TRIM(loyalty_id)), '') AS loyalty_id_norm,
    LOWER(TRIM(email)) AS email_clean,
    REGEXP_REPLACE(IFNULL(phone, ''), r'[^0-9]', '') AS phone_digits,
    updated_at
  FROM ${ctx.ref("crm_customers")}
),

digits AS (
  SELECT
    * EXCEPT (phone_digits),
    IF(LENGTH(phone_digits) = 11 AND STARTS_WITH(phone_digits, '1'),
       SUBSTR(phone_digits, 2), phone_digits) AS phone10
  FROM src
),

norm AS (
  SELECT
    source_customer_id,
    source_system,
    loyalty_id_norm,
    updated_at,
    IF(
      REGEXP_CONTAINS(email_clean, r'^[^@[:space:]]+@[^@[:space:]]+[.][a-z]{2,}$')
        AND email_clean NOT IN ('noemail@noemail.com', 'none@none.com', 'na@na.com', 'test@test.com'),
      email_clean, NULL) AS email_norm,
    IF(
      REGEXP_CONTAINS(phone10, r'^[2-9][0-9]{2}[2-9][0-9]{6}$')
        AND phone10 NOT IN ('0000000000', '5555555555', '1234567890', '9999999999'),
      phone10, NULL) AS phone_norm
  FROM digits
),

t1 AS (
  SELECT *, IF(loyalty_id_norm IS NOT NULL, CONCAT('L|', loyalty_id_norm), NULL) AS anchor_t1
  FROM norm
),

email_anchor AS (
  SELECT email_norm, ANY_VALUE(anchor_t1) AS anchor, COUNT(DISTINCT anchor_t1) AS n_anchors
  FROM t1
  WHERE email_norm IS NOT NULL AND anchor_t1 IS NOT NULL
  GROUP BY email_norm
),
t2 AS (
  SELECT
    t1.*,
    COALESCE(t1.anchor_t1, IF(ea.n_anchors = 1, ea.anchor, NULL)) AS anchor_t2,
    (t1.anchor_t1 IS NULL AND IFNULL(ea.n_anchors, 0) > 1) AS email_ambiguous
  FROM t1
  LEFT JOIN email_anchor AS ea USING (email_norm)
),

phone_anchor AS (
  SELECT phone_norm, ANY_VALUE(anchor_t2) AS anchor, COUNT(DISTINCT anchor_t2) AS n_anchors
  FROM t2
  WHERE phone_norm IS NOT NULL AND anchor_t2 IS NOT NULL
  GROUP BY phone_norm
),
t3 AS (
  SELECT
    t2.*,
    COALESCE(t2.anchor_t2,
             IF(pa.n_anchors = 1 AND NOT t2.email_ambiguous, pa.anchor, NULL)) AS anchor_t3,
    (t2.anchor_t2 IS NULL AND IFNULL(pa.n_anchors, 0) > 1) AS phone_ambiguous
  FROM t2
  LEFT JOIN phone_anchor AS pa USING (phone_norm)
),

t4 AS (
  SELECT
    *,
    IF(anchor_t3 IS NULL AND email_norm IS NOT NULL
         AND NOT email_ambiguous AND NOT phone_ambiguous,
       CONCAT('E|', email_norm), NULL) AS anchor_guest_email
  FROM t3
),
guest_phone_anchor AS (
  SELECT phone_norm, ANY_VALUE(anchor_guest_email) AS anchor,
         COUNT(DISTINCT anchor_guest_email) AS n_anchors
  FROM t4
  WHERE phone_norm IS NOT NULL AND anchor_guest_email IS NOT NULL
  GROUP BY phone_norm
),
resolved AS (
  SELECT
    t4.*,
    gpa.n_anchors AS guest_phone_anchors,
    COALESCE(
      t4.anchor_t3,
      t4.anchor_guest_email,
      IF(NOT t4.email_ambiguous AND NOT t4.phone_ambiguous AND gpa.n_anchors = 1, gpa.anchor, NULL),
      IF(NOT t4.email_ambiguous AND NOT t4.phone_ambiguous
           AND t4.phone_norm IS NOT NULL AND gpa.n_anchors IS NULL,
         CONCAT('P|', t4.phone_norm), NULL),
      CONCAT('S|', t4.source_customer_id)
    ) AS anchor_key
  FROM t4
  LEFT JOIN guest_phone_anchor AS gpa USING (phone_norm)
)

SELECT
  CONCAT('MC_', SUBSTR(TO_HEX(SHA256(anchor_key)), 1, 16)) AS master_customer_id,
  source_customer_id,
  source_system,
  CASE
    WHEN anchor_t1 IS NOT NULL THEN 'LOYALTY_ID'
    WHEN anchor_t2 IS NOT NULL THEN 'EMAIL'
    WHEN anchor_t3 IS NOT NULL THEN 'PHONE'
    WHEN anchor_guest_email IS NOT NULL THEN 'GUEST_EMAIL'
    WHEN STARTS_WITH(anchor_key, 'E|') THEN 'GUEST_PHONE_TO_EMAIL'
    WHEN STARTS_WITH(anchor_key, 'P|') THEN 'GUEST_PHONE'
    ELSE 'UNMATCHED'
  END AS match_rule,
  SUBSTR(anchor_key, 1, 1) AS anchor_type,
  loyalty_id_norm,
  email_norm,
  phone_norm,
  (email_ambiguous OR phone_ambiguous OR IFNULL(guest_phone_anchors, 0) > 1) AS is_ambiguous,
  COUNT(*) OVER (PARTITION BY anchor_key) AS cluster_size,
  updated_at AS source_updated_at,
  CURRENT_TIMESTAMP() AS _resolved_at
FROM resolved
`);
