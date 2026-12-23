"""The S-expressions KiCad files are made of."""
import re
from typing import Union

Node = list[Union[str, "Node"]]

TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse(text: str) -> Node:
    """The first expression of a file, as nested lists of strings."""
    stack: list[Node] = [[]]
    for match in TOKEN.finditer(text):
        token = match[0]
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) < 2:
                raise ValueError("unbalanced brackets")
            done = stack.pop()
            stack[-1].append(done)
        elif token[0] == '"':
            stack[-1].append(re.sub(r"\\(.)", r"\1", token[1:-1]))
        else:
            stack[-1].append(token)
    if len(stack) != 1 or not stack[0] or isinstance(stack[0][0], str):
        raise ValueError("not a KiCad file")
    return stack[0][0]


def children(node: Node, name: str) -> list[Node]:
    return [child for child in node if isinstance(child, list) and child and child[0] == name]


def child(node: Node, name: str) -> Node | None:
    found = children(node, name)
    return found[0] if found else None


def values(node: Node, name: str) -> list[str]:
    """The plain values of a child: (at 1 2 90) -> ["1", "2", "90"]; empty if it is not there."""
    found = child(node, name)
    return [v for v in found[1:] if isinstance(v, str)] if found else []


def numbers(node: Node, name: str) -> list[float]:
    out = []
    for value in values(node, name):
        try:
            out.append(float(value))
        except ValueError:            # (at 1 2 unlocked)
            pass
    return out
