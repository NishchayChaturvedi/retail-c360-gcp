// Phase 3 corpus, loaded by run_phase3.sh corpus (bq load from GCS). Dataform reads it as a source.
[
  ["product_catalog_rich", "Template-generated product attributes and descriptions, 1 row per SKU"],
  ["customer_interactions", "Template-generated returns narratives, reviews and support chats (no contact PII)"],
].forEach(([name, description]) => declare({ schema: "c360_silver", name, description }));
