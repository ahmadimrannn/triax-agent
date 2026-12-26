"""Render a saved style demonstration without provider calls."""

import argparse
import json
from pathlib import Path


def render(data: dict) -> str:
    formal = data["guides"]["formal"]
    casual = data["guides"]["casual"]
    def cell(text):
        return str(text).replace("|", "\\|").replace("\n", "<br>")
    lines = ["# Phase 34 style demonstration", "", f"Ticket: {data['ticket']}", "",
             "| Measurement | Formal | Casual |", "| --- | --- | --- |",
             f"| Reply | {cell(formal['reply'])} | {cell(casual['reply'])} |",
             f"| Word count | {formal['word_count']} | {casual['word_count']} |",
             f"| Word limit | {formal['config']['max_reply_words']} | {casual['config']['max_reply_words']} |",
             f"| Required line | {cell(formal['config']['language_styles']['en']['required_lines'][0])} | "
             f"{cell(casual['config']['language_styles']['en']['required_lines'][0])} |",
             f"| Violations | {cell(formal['violations'])} | {cell(casual['violations'])} |",
             f"| Invalid citations | {cell(formal['invalid_citations'])} | {cell(casual['invalid_citations'])} |", "",
             "The same ticket and retrieved evidence were used for both drafts. Counts are measured in code; "
             "they do not measure tone quality.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(render(json.loads(args.input.read_text(encoding="utf-8"))), encoding="utf-8")


if __name__ == "__main__":
    main()
