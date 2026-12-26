"""Clone the eval KB into a new Phase 34 tenant without provider calls."""

import os
import argparse
import re

from psycopg.types.json import Jsonb


def evaluation_config():
    from config.tenant_config import TenantConfig

    texts = {
        "en": ("Hi {name},", "Hi there,", "Best regards,\nSupport Team"),
        "es": ("Hola {name},", "Hola,", "Saludos,\nEquipo de soporte"),
        "hi": ("नमस्ते {name},", "नमस्ते,", "धन्यवाद,\nसहायता टीम"),
        "ur": ("سلام {name}،", "سلام،", "شکریہ،\nسپورٹ ٹیم"),
        "roman_ur": ("Assalam o alaikum {name},", "Assalam o alaikum,", "Shukriya,\nSupport team"),
    }
    styles = {language: {"greeting": greeting, "greeting_no_name": fallback, "sign_off": signoff,
                         "sign_off_no_name": signoff, "required_lines": []}
              for language, (greeting, fallback, signoff) in texts.items()}
    return TenantConfig(enabled_languages=list(texts), language_styles=styles, auto_send_non_english=True,
                        scope_description="Brightpath Cloud SaaS support for APIs, webhooks, billing and accounts.").model_dump()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", default="eval-phase34-20261226")
    parser.add_argument("--ban-word")
    args = parser.parse_args()
    if not re.fullmatch(r"eval-phase34-[a-zA-Z0-9_-]+", args.slug):
        parser.error("slug must start with eval-phase34-")
    from evals.eval_core.env import assert_eval_db_isolation, load_eval_env
    load_eval_env()
    if os.getenv("EVAL_MODE") != "1":
        raise RuntimeError("Phase 34 setup requires EVAL_MODE=1")
    print(f"Eval database host: {assert_eval_db_isolation()}")
    import psycopg

    slug = args.slug
    cfg = evaluation_config()
    if args.ban_word:
        cfg["banned_words"] = [args.ban_word]
    with psycopg.connect(os.environ["EVAL_DATABASE_URL"]) as conn:
        if conn.execute("SELECT 1 FROM tenants WHERE slug = %s", (slug,)).fetchone():
            raise RuntimeError("Phase 34 tenant already exists; inspect it rather than overwriting it")
        source = conn.execute("SELECT id FROM tenants WHERE slug = 'eval-brightpath'").fetchone()
        if not source:
            raise RuntimeError("Source eval tenant is missing")
        docs = conn.execute("SELECT id, title, source, content_hash FROM documents WHERE tenant_id = %s", (source[0],)).fetchall()
        if not docs:
            raise RuntimeError("Source eval tenant has no documents")
        tenant_id = conn.execute("""INSERT INTO tenants (name, slug, status, config)
                                 VALUES (%s, %s, 'active', %s) RETURNING id""",
                                 ("Phase 34 Evaluation", slug, Jsonb(cfg))).fetchone()[0]
        chunk_count = 0
        for source_id, title, origin, digest in docs:
            new_id = conn.execute("""INSERT INTO documents (tenant_id, title, source, content_hash)
                                   VALUES (%s, %s, %s, %s) RETURNING id""",
                                  (tenant_id, title, origin, digest)).fetchone()[0]
            result = conn.execute("""INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index)
                                  SELECT %s, %s, chunk_text, embedding, chunk_index FROM document_chunks
                                  WHERE tenant_id = %s AND document_id = %s""",
                                  (tenant_id, new_id, source[0], source_id))
            chunk_count += result.rowcount
        print(f"Created {slug}: {len(docs)} documents and {chunk_count} copied chunks; no provider calls")


if __name__ == "__main__":
    main()
