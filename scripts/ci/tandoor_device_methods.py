"""Read JUnit 4 method declarations from class files without loading edited code.

Parse only JVMS 4.1, 4.4, 4.6 and 4.7.16 metadata. This is not a JVM bytecode
verifier. Unknown formats or ambiguous test identities block substitution.
"""
import io
import re

MAX_CLASS = 8 * 1024 * 1024
TEST = b"Lorg/junit/Test;"
IGNORE = b"Lorg/junit/Ignore;"


def require(condition):
    if not condition:
        raise ValueError("Invalid edited test metadata")


class Reader:
    def __init__(self, data):
        self.stream = io.BytesIO(data)

    def read(self, size):
        data = self.stream.read(size)
        require(len(data) == size)
        return data

    def number(self, width=2):
        return int.from_bytes(self.read(width), "big")

    def end(self):
        require(not self.stream.read(1))


def constants(reader):
    # Only UTF8 and Class entries are needed. Keep strings in their original
    # modified UTF-8 form, including Kotlin metadata and literal null escapes.
    widths = {3: 4, 4: 4, 5: 8, 6: 8, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4,
              15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
    count = reader.number()
    strings = {}
    classes = {}
    index = 1
    while index < count:
        tag = reader.number(1)
        if tag == 1:
            strings[index] = reader.read(reader.number())
        elif tag == 7:
            classes[index] = reader.number()
        else:
            require(tag in widths)
            reader.read(widths[tag])
            if tag in (5, 6):  # long and double take two slots
                index += 1
        index += 1
    require(index == count)
    return strings, classes


def element(reader, strings, depth):
    require(depth < 32)
    tag = reader.read(1)
    if tag in b"BCDFIJSZsc":
        reader.read(2)
    elif tag == b"e":
        reader.read(4)
    elif tag == b"@":
        annotation(reader, strings, depth + 1)
    elif tag == b"[":
        for _ in range(reader.number()):
            element(reader, strings, depth + 1)
    else:
        raise ValueError


def annotation(reader, strings, depth):
    name = strings[reader.number()]
    pairs = reader.number()
    if name == b"Lorg/junit/runner/RunWith;":
        require(pairs == 1 and strings[reader.number()] == b"value" and reader.read(1) == b"c")
        require(strings[reader.number()] == b"Landroidx/test/ext/junit/runners/AndroidJUnit4;")
        return name
    for _ in range(pairs):
        require(reader.number() in strings)
        element(reader, strings, depth)
    return name


def attributes(reader, strings):
    annotations = set()
    visible = code = False
    for _ in range(reader.number()):
        name = strings[reader.number()]
        data = reader.read(reader.number(4))
        if name == b"RuntimeVisibleAnnotations":
            require(not visible)
            visible = True
            body = Reader(data)
            for _ in range(body.number()):
                descriptor = annotation(body, strings, 0)
                require(descriptor not in annotations)
                annotations.add(descriptor)
            body.end()
        elif name == b"Code":
            require(not code and len(data) >= 12)
            code = True
    return annotations, code


def declared(path, cls, *, host=False):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_CLASS)
    with path.open("rb") as stream:
        data = stream.read(MAX_CLASS + 1)
    require(len(data) <= MAX_CLASS)
    reader = Reader(data)
    require(reader.read(4) == b"\xca\xfe\xba\xbe")
    require(reader.number() == 0 and reader.number() >= 52)  # JVM 8+, no preview
    strings, classes = constants(reader)
    try:
        access = reader.number()
        require(access & 1 and not access & 0x0600)  # public, concrete class
        require(strings[classes[reader.number()]] == cls.replace(".", "/").encode("ascii"))
        superclass = reader.number()
        interfaces = reader.number()
        if host:
            # The host proof only accounts for directly declared methods.
            require(strings[classes[superclass]] == b"java/lang/Object" and interfaces == 0)
        reader.read(2 * interfaces)
        for _ in range(reader.number()):  # fields
            reader.read(6)
            attributes(reader, strings)
        methods = set()
        for _ in range(reader.number()):
            flags = reader.number()
            name = strings[reader.number()]
            signature = strings[reader.number()]
            annotations, code = attributes(reader, strings)
            if TEST in annotations:
                # JUnit requires a public, non-static, zero-argument void method.
                require(flags in (0x0001, 0x0011) and code and signature == b"()V")  # public, optionally final
                # Host Kotlin backtick names can include punctuation and spaces.
                pattern = rb"[A-Za-z_][A-Za-z_0-9 ',]*" if host else rb"[A-Za-z_][A-Za-z_0-9]*"
                require(IGNORE not in annotations and re.fullmatch(pattern, name))
                method = name.decode("ascii")
                require(method not in methods)
                methods.add(method)
        annotations, _ = attributes(reader, strings)
        require(IGNORE not in annotations)
        reader.end()
        require(methods)
        return methods
    except KeyError:
        raise ValueError("Invalid edited test metadata") from None
