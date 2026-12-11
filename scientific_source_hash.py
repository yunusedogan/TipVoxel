"""Test-only source integrity guard, independent of ast.dump formatting.

Hash exact protected definition lines (including decorators and comments),
normalizing only CRLF/CR line endings to LF. AST is used solely to locate
source spans, not to serialize the tree. Baselines come from the original
29 November 2026 sources, not from the application under test.
"""
import ast
import hashlib


def definition_hashes(source):
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = source.split("\n")
    result = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            text = "\n".join(lines[first - 1:node.end_lineno])
            result[node.name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return result
