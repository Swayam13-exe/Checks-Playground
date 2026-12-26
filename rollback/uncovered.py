"""Which changed lines did the rehearsal actually run?"""
import ast


def code_lines(code):
    lines = {line for _, _, line in code.co_lines() if line}
    for const in code.co_consts:
        if hasattr(const, "co_lines"):
            lines |= code_lines(const)
    return lines


def statements(node, in_function=False):
    """(first line, last line of the statement itself, is a declaration) for each statement."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.stmt, ast.excepthandler)) or type(child).__name__ == "match_case":
            start = getattr(child, "lineno", None) or child.pattern.lineno
            body = getattr(child, "body", None)
            # A compound statement owns only its header; its body has its own statements.
            end = max(start, body[0].lineno - 1) if body else child.end_lineno
            declares = not in_function and isinstance(
                child, (ast.Assign, ast.AnnAssign, ast.AugAssign))
            yield start, end, declares
        yield from statements(child, in_function or isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef)))


def classify(source, changed, executed):
    """Split changed line numbers into (never ran, declarations that only ran on import)."""
    runnable = code_lines(compile(source, "<changed>", "exec"))
    spans = list(statements(ast.parse(source)))
    text = source.split("\n")
    never, declared = [], []
    for line in changed:
        if line > len(text) or text[line - 1].strip().startswith("#") or not text[line - 1].strip():
            continue
        owners = [s for s in spans if s[0] <= line <= s[1]]
        start, end, declares = max(owners, key=lambda s: s[0]) if owners else (line, line, False)
        if line in runnable:
            ran = line in executed
        else:  # part of a longer statement that has no line of its own
            own = runnable.intersection(range(start, end + 1))
            if not own:
                continue  # docstring, else:, closing bracket
            ran = bool(own & executed)
        if not ran:
            never.append(line)
        elif declares:
            declared.append(line)
    return never, declared


def blocks(lines):
    """[3, 4, 5, 9] -> [(3, 5), (9, 9)]"""
    found = []
    for line in lines:
        if found and line == found[-1][1] + 1:
            found[-1] = (found[-1][0], line)
        else:
            found.append((line, line))
    return found
