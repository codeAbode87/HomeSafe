"""Recognize ordinary Kotlin tests and the two audited InnerApp generators for native evidence."""
import json
import re


_PACKAGE = "com.meticulouscreations.homesafe"
_ID = r"[A-Za-z_][A-Za-z_0-9]*"
SOURCE_PATH = re.compile(
    r"(?:(app|core-data|core-model|shared|features/(?:atlas|car3d|finance|fitness|home|packages|weather))"
    r"/src/androidDeviceTest|androidApp/src/androidTest)"
    rf"/kotlin/(com/meticulouscreations/homesafe(?:/{_ID})*)/({_ID}Test)\.kt"
)
# Consume each string or comment as one token. An unmatched opener, nested
# comment or unsupported raw string leaves the change with Gradle and Axiom.
_LEXEME = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"{3}[^\n]*?"{3}|"{3}|"(?:\\[^\n]|[^"\\\n])*"|'(?:\\[^\n]|[^'\\\n])'|/\*|\*/|["'`]""",
    re.S,
)
_TEST = re.compile(rf"@Test\s+fun\s+({_ID})\s*\(\s*\)\s*(?:\{{|=(?!=))")
_LIFECYCLE = re.compile(r"@(?:(Before|After)\s+fun\s+|get:(Rule)\s+val\s+)")
_RUNNER = "@RunWith(AndroidJUnit4::class)"
_CLASS_ANNOTATIONS = {_RUNNER, "@OptIn(ExperimentalTestApi::class)", '@Suppress("")'}

_JOURNEYS = _PACKAGE + ".integration."
PARAMETER_ARITY = {
    _JOURNEYS + "AppHandoffJourneyTest": 1,
    _JOURNEYS + "AppReplacementJourneyTest": 2,
}
# Match the literal name template and generator before masking string values.
# Any change to the parameter contract requires rechecking the expected IDs.
_COMMON_IMPORTS = {
    "androidx.compose.ui.test.hasTestTag", "org.junit.runner.RunWith", "org.junit.runners.Parameterized",
    "kotlin.test.Test", _PACKAGE + ".ui.screens.InnerApp", _PACKAGE + ".navigation.ShellCommand",
    _PACKAGE + ".navigation.ShellCommands", _PACKAGE + ".navigation.TopLevelRoute",
}
_EXTRA_IMPORTS = {
    1: {"androidx.compose.ui.test.hasText"} | {
        _PACKAGE + ".navigation." + name
        for name in ("MomentDeepLink", "MomentDeepLinks", "PackageDeepLink", "PackageDeepLinks")
    },
    2: {"kotlin.test.assertEquals"},
}
_GENERATORS = {
    1: """@RunWith(Parameterized::class)
class AppHandoffJourneyTest(private val app: InnerApp) {
    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun apps() = InnerApp.entries.toList()
    }
""",
    2: """@RunWith(Parameterized::class)
class AppReplacementJourneyTest(private val from: InnerApp, private val to: InnerApp) {
    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0} to {1}")
        fun switches() = InnerApp.entries.flatMap { from ->
            InnerApp.entries.filterNot { it == from }.map { to -> arrayOf(from, to) }
        }
    }
""",
}


def _require(condition):
    if not condition:
        raise ValueError("Unsupported device test source")


def _mask(match):
    token = match[0]
    if token.startswith(("//", "/*")):
        _require(token != "/*" and "/*" not in token[2:] and "@Test" not in token)
        return " " + "\n" * token.count("\n")
    if token.startswith('"""'):
        # Only single-line JSON objects, with neither Kotlin interpolation
        # nor extra quotes that could shift the closing delimiter.
        payload = token[3:-3]
        _require(payload.startswith("{") and payload.endswith("}")
                 and not match.string.startswith('"', match.end())
                 and not any(c in payload for c in ("$", "@", "\\")))
        try:
            _require(isinstance(json.loads(payload), dict))
        except (ValueError, RecursionError):
            raise ValueError("Unsupported device test source") from None
        return '""'
    _require(len(token) >= 2 and token[0] in ("'", '"'))
    # Only simple templates. Nested string literals can change where a Kotlin
    # template ends and expose tokens that are still inside the string.
    _require("${" not in re.sub(r"\$\{[a-zA-Z0-9_. *()]+\}", "", token))
    return '""'


def parse(path: str, data: bytes) -> tuple[str, str, tuple[str, ...]]:
    """Return suite, binary class name and declared test method names. Never log input."""
    _require(isinstance(path, str) and isinstance(data, bytes) and 0 < len(data) <= 256 * 1024)
    match = SOURCE_PATH.fullmatch(path)
    _require(match)
    module, package, name = match.groups()
    package = package.replace("/", ".")
    suite = module.split("/")[-1] if module else "e2e"
    if suite == "app" and (package + ".").startswith(_PACKAGE + ".integration."):
        suite = "journeys"

    try:
        source = data.decode().replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ValueError("Invalid device test source") from None
    _require(not re.search(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]", source))
    cls = f"{package}.{name}"
    arity = PARAMETER_ARITY.get(cls)
    if _JOURNEYS + name in PARAMETER_ARITY:
        _require(arity and suite == "journeys")
        prefix, declaration, rest = source.partition(_GENERATORS[arity])
        _require(declaration and prefix.endswith("\n"))
        # Mask the prefix independently. A generator inside a comment or raw
        # string cannot stand in for the actual class declaration.
        source = _LEXEME.sub(_mask, prefix) + f"class {name} {{\n" + rest
    # Android Notification.when is a Java field whose name Kotlin reserves.
    code = _LEXEME.sub(_mask, source.replace(".`when`", ".when"))
    header, opening, body = code.partition("{")
    lines = [line.strip() for line in header.splitlines() if line.strip()]
    _require(opening and lines and lines[0] == f"package {package}" and lines[-1] == f"class {name}")
    imports = {}
    annotations = set()
    for line in lines[1:-1]:
        if line in _CLASS_ANNOTATIONS:
            _require(line not in annotations)
            annotations.add(line)
        else:
            _require(not annotations and re.fullmatch(rf"import {_ID}(?:\.{_ID})+", line))
            symbol = line.rsplit(".", 1)[-1]
            _require(symbol not in imports)
            imports[symbol] = line[7:]
    _require(imports.get("Test") in {"kotlin.test.Test", "org.junit.Test"})
    if arity:
        _require(not annotations and set(imports.values()) == _COMMON_IMPORTS | _EXTRA_IMPORTS[arity])
        _require(not re.search(r"\b(?:companion|constructor|object)\b", body))
    if _RUNNER in annotations:
        _require(imports.get("RunWith") == "org.junit.runner.RunWith"
                 and imports.get("AndroidJUnit4") == "androidx.test.ext.junit.runners.AndroidJUnit4")

    # Count only direct methods. Nested classes and unexpected annotations
    # (Ignore, JvmName, custom runners etc.) make the entire file ineligible.
    _require(not re.search(r"(?<!::)\bclass\b|\b(?:interface|typealias|package|import)\b", body))
    stack = ["{"]
    methods = []
    class_closed = False
    closing = {"}": "{", ")": "(", "]": "["}
    for token in re.finditer(r"[{}()\[\]@]", body):
        char = token[0]
        if char == "@":
            _require(not class_closed and stack == ["{"])
            # A modifier or other declaration on the same line is ambiguous.
            start = body.rfind("\n", 0, token.start()) + 1
            _require(not body[start:token.start()].strip())
            test = _TEST.match(body, token.start())
            if test:
                methods.append(test[1])
            else:
                _require(not arity)
                other = _LIFECYCLE.match(body, token.start())
                _require(other)
                symbol = other[1] or other[2]
                _require(imports.get(symbol) == f"org.junit.{symbol}")
        elif char in closing:
            _require(stack and stack.pop() == closing[char])
            if not stack and not class_closed:
                class_closed = True
                # The end-to-end suite has a private top-level UI helper.
                tail = body[token.end():].strip()
                _require(not tail or (suite == "e2e" and tail.startswith("private fun UiDevice.")))
        else:
            stack.append(char)
    _require(not stack and methods and len(set(methods)) == len(methods))
    return suite, cls, tuple(methods)
