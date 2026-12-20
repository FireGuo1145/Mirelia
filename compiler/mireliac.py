#!/usr/bin/env python3
"""
Mirelia Prototype Compiler (mireliac)
-------------------------------------
Zero-builtin, module-based (import/export), inline-assembly-rooted systems language compiler.
Supports:
  - Lexer & Recursive-Descent Parser
  - Strict import/export module resolver (zero implicit builtins)
  - `struct` and `class` declarations with fields, `static fn`, and `self` instance methods
  - Unified JS-style dot (`.`) member, method, static method, and namespace access
  - Structured `asm [volatile] { ... : out(...) : in(...) : clobber(...) }`
  - `naked fn` (zero prologue/epilogue)
  - Backends: aarch64-macos (default) and x86_64-linux
"""

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# =============================================================================
# 1. Lexer
# =============================================================================

KEYWORDS = {
    "import", "export", "from", "as", "extern",
    "fn", "naked", "static", "self", "let", "var", "const",
    "struct", "class",
    "if", "else", "while", "break", "continue", "return",
    "asm", "volatile",
    "mut", "true", "false", "void", "never",
}

TOKEN_SPEC = [
    ("COMMENT_LINE", r"//[^\n]*"),
    ("COMMENT_BLOCK", r"/\*[\s\S]*?\*/"),
    ("STRING", r'"(?:\\.|[^"\\])*"'),
    ("CHAR", r"'(?:\\.|[^'\\])'"),
    ("HEX", r"0[xX][0-9a-fA-F_]+"),
    ("INT", r"[0-9][0-9_]*"),
    ("ARROW", r"->"),
    ("SHL", r"<<"),
    ("SHR", r">>"),
    ("EQEQ", r"=="),
    ("NEQ", r"!="),
    ("LE", r"<="),
    ("GE", r">="),
    ("ANDAND", r"&&"),
    ("OROR", r"\|\|"),
    ("IDENT", r"[A-Za-z_][A-Za-z0-9_]*"),
    ("LBRACE", r"\{"),
    ("RBRACE", r"\}"),
    ("LPAREN", r"\("),
    ("RPAREN", r"\)"),
    ("LBRACKET", r"\["),
    ("RBRACKET", r"\]"),
    ("COMMA", r","),
    ("COLON", r":"),
    ("SEMI", r";"),
    ("DOT", r"\."),
    ("PLUS", r"\+"),
    ("MINUS", r"-"),
    ("STAR", r"\*"),
    ("SLASH", r"/"),
    ("PERCENT", r"%"),
    ("AMP", r"&"),
    ("PIPE", r"\|"),
    ("CARET", r"\^"),
    ("BANG", r"!"),
    ("LT", r"<"),
    ("GT", r">"),
    ("EQ", r"="),
    ("WS", r"[ \t\r\n]+"),
]

MASTER_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKEN_SPEC))


@dataclass
class Token:
    kind: str
    value: str
    line: int
    col: int


def decode_string_literal(raw: str) -> bytes:
    inner = raw[1:-1]
    out = bytearray()
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            if nxt == "n":
                out.append(10)
            elif nxt == "r":
                out.append(13)
            elif nxt == "t":
                out.append(9)
            elif nxt == "0":
                out.append(0)
            elif nxt == "\\":
                out.append(ord("\\"))
            elif nxt == '"':
                out.append(ord('"'))
            else:
                out.extend(nxt.encode("utf-8"))
            i += 2
        else:
            out.extend(ch.encode("utf-8"))
            i += 1
    return bytes(out)


def tokenize(source: str, filename: str) -> List[Token]:
    tokens: List[Token] = []
    line = 1
    line_start = 0
    pos = 0
    n = len(source)
    while pos < n:
        m = MASTER_RE.match(source, pos)
        if not m:
            col = pos - line_start + 1
            raise SyntaxError(f"{filename}:{line}:{col}: Unexpected character {source[pos]!r}")
        kind = m.lastgroup
        val = m.group()
        col = pos - line_start + 1
        if kind in ("WS", "COMMENT_LINE", "COMMENT_BLOCK"):
            newlines = val.count("\n")
            if newlines:
                line += newlines
                line_start = m.end() - (len(val) - val.rfind("\n") - 1)
        else:
            if kind == "IDENT" and val in KEYWORDS:
                kind = val.upper()
            tokens.append(Token(kind, val, line, col))
        pos = m.end()
    tokens.append(Token("EOF", "", line, pos - line_start + 1))
    return tokens


# =============================================================================
# 2. AST Definitions
# =============================================================================

@dataclass
class TypeRef:
    name: str  # e.g. "i64", "[]u8", "File", "io.File"

    def is_slice(self) -> bool:
        return self.name.startswith("[]")


@dataclass
class ImportItem:
    name: str
    alias: str


@dataclass
class ImportDecl:
    path: str
    items: Optional[List[ImportItem]] = None
    namespace: Optional[str] = None
    line: int = 0


def decode_char_literal(raw: str) -> int:
    b = decode_string_literal('"' + raw[1:-1].replace("\\'", "'") + '"')
    return b[0] if b else 0


@dataclass
class ConstDecl:
    name: str
    type_ref: TypeRef
    value: "Expr"
    exported: bool
    line: int = 0


@dataclass
class GlobalVarDecl:
    name: str
    type_ref: TypeRef
    init: "Expr"
    exported: bool
    line: int = 0


@dataclass
class Param:
    name: str
    type_ref: TypeRef


@dataclass
class FuncDecl:
    name: str
    params: List[Param]
    ret_type: TypeRef
    body: List["Stmt"]
    exported: bool
    naked: bool = False
    link_name: Optional[str] = None
    is_static: bool = False
    has_self: bool = False
    owner_type: Optional[str] = None
    is_extern: bool = False
    extern_abi: Optional[str] = None
    line: int = 0


@dataclass
class FieldDecl:
    name: str
    type_ref: TypeRef


@dataclass
class TypeDecl:
    kind: str  # "struct" or "class"
    name: str
    fields: List[FieldDecl]
    methods: List[FuncDecl]
    exported: bool
    line: int = 0


@dataclass
class ModuleAST:
    path: str
    imports: List[ImportDecl] = field(default_factory=list)
    consts: List[ConstDecl] = field(default_factory=list)
    globals: List[GlobalVarDecl] = field(default_factory=list)
    types: List[TypeDecl] = field(default_factory=list)
    funcs: List[FuncDecl] = field(default_factory=list)


# Statements
class Stmt:
    pass


@dataclass
class VarDeclStmt(Stmt):
    name: str
    mutable: bool
    type_ref: TypeRef
    init: "Expr"
    line: int = 0


@dataclass
class AssignStmt(Stmt):
    name: str
    value: "Expr"
    line: int = 0


@dataclass
class FieldAssignStmt(Stmt):
    target_name: str  # e.g. "self" or local variable name
    field_name: str
    value: "Expr"
    line: int = 0


@dataclass
class ReturnStmt(Stmt):
    value: Optional["Expr"]
    line: int = 0


@dataclass
class IfStmt(Stmt):
    cond: "Expr"
    then_body: List[Stmt]
    else_body: Optional[List[Stmt]]
    line: int = 0


@dataclass
class WhileStmt(Stmt):
    cond: "Expr"
    body: List[Stmt]
    line: int = 0


@dataclass
class BreakStmt(Stmt):
    line: int = 0


@dataclass
class ContinueStmt(Stmt):
    line: int = 0


@dataclass
class ExprStmt(Stmt):
    expr: "Expr"
    line: int = 0


@dataclass
class AsmOutput:
    mode: str  # "out" or "inout"
    reg: str
    var_name: str


@dataclass
class AsmInput:
    reg: str
    expr: "Expr"


@dataclass
class AsmStmt(Stmt):
    volatile: bool
    instructions: List[str]
    outputs: List[AsmOutput]
    inputs: List[AsmInput]
    clobbers: List[str]
    line: int = 0


# Expressions
class Expr:
    pass


@dataclass
class IntLit(Expr):
    value: int


@dataclass
class StrLit(Expr):
    raw_bytes: bytes


@dataclass
class BoolLit(Expr):
    value: bool


@dataclass
class IdentExpr(Expr):
    name: str


@dataclass
class FieldExpr(Expr):
    target: Expr
    field_name: str


@dataclass
class StructInitExpr(Expr):
    type_name: str
    namespace: Optional[str]
    field_inits: List[Tuple[str, Expr]]


@dataclass
class CallExpr(Expr):
    callee: Expr
    args: List[Expr]


@dataclass
class UnaryExpr(Expr):
    op: str
    operand: Expr


@dataclass
class BinaryExpr(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class CastExpr(Expr):
    expr: Expr
    target_type: TypeRef


# =============================================================================
# 3. Recursive-Descent Parser
# =============================================================================

class Parser:
    def __init__(self, tokens: List[Token], filename: str):
        self.tokens = tokens
        self.filename = filename
        self.pos = 0

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def expect(self, kind: str) -> Token:
        tok = self.cur()
        if tok.kind != kind:
            raise SyntaxError(
                f"{self.filename}:{tok.line}:{tok.col}: Expected {kind}, got {tok.kind} ({tok.value!r})"
            )
        self.pos += 1
        return tok

    def match(self, kind: str) -> Optional[Token]:
        if self.cur().kind == kind:
            tok = self.cur()
            self.pos += 1
            return tok
        return None

    def parse_module(self) -> ModuleAST:
        mod = ModuleAST(path=self.filename)
        while self.cur().kind != "EOF":
            tok = self.cur()
            if tok.kind == "IMPORT":
                mod.imports.append(self.parse_import())
            elif tok.kind == "EXPORT":
                self.parse_export_item(mod)
            elif tok.kind == "CONST":
                mod.consts.append(self.parse_const(exported=False))
            elif tok.kind == "VAR":
                mod.globals.append(self.parse_global_var(exported=False))
            elif tok.kind == "EXTERN":
                mod.funcs.append(self.parse_extern_func(exported=False, link_name=None))
            elif tok.kind in ("STRUCT", "CLASS"):
                mod.types.append(self.parse_type_decl(exported=False))
            elif tok.kind in ("FN", "NAKED"):
                mod.funcs.append(self.parse_func(exported=False, link_name=None))
            else:
                raise SyntaxError(
                    f"{self.filename}:{tok.line}:{tok.col}: Unexpected top-level token {tok.value!r}"
                )
        return mod

    def parse_import(self) -> ImportDecl:
        tok = self.expect("IMPORT")
        if self.match("STAR"):
            self.expect("AS")
            ns = self.expect("IDENT").value
            self.expect("FROM")
            path = decode_string_literal(self.expect("STRING").value).decode("utf-8")
            self.expect("SEMI")
            return ImportDecl(path=path, items=None, namespace=ns, line=tok.line)

        self.expect("LBRACE")
        items: List[ImportItem] = []
        while self.cur().kind != "RBRACE":
            name = self.expect("IDENT").value
            alias = name
            if self.match("AS"):
                alias = self.expect("IDENT").value
            items.append(ImportItem(name=name, alias=alias))
            if not self.match("COMMA"):
                break
        self.expect("RBRACE")
        self.expect("FROM")
        path = decode_string_literal(self.expect("STRING").value).decode("utf-8")
        self.expect("SEMI")
        return ImportDecl(path=path, items=items, namespace=None, line=tok.line)

    def parse_export_item(self, mod: ModuleAST) -> None:
        self.expect("EXPORT")
        link_name: Optional[str] = None
        if self.match("LPAREN"):
            attr = self.expect("IDENT").value
            if attr != "link_name":
                raise SyntaxError(f"{self.filename}:{self.cur().line}: Unknown export attribute {attr!r}")
            self.expect("EQ")
            link_name = decode_string_literal(self.expect("STRING").value).decode("utf-8")
            self.expect("RPAREN")

        if self.cur().kind == "CONST":
            mod.consts.append(self.parse_const(exported=True))
        elif self.cur().kind == "VAR":
            mod.globals.append(self.parse_global_var(exported=True))
        elif self.cur().kind == "EXTERN":
            mod.funcs.append(self.parse_extern_func(exported=True, link_name=link_name))
        elif self.cur().kind in ("STRUCT", "CLASS"):
            mod.types.append(self.parse_type_decl(exported=True))
        elif self.cur().kind in ("FN", "NAKED"):
            mod.funcs.append(self.parse_func(exported=True, link_name=link_name))
        else:
            tok = self.cur()
            raise SyntaxError(
                f"{self.filename}:{tok.line}:{tok.col}: Expected fn, naked fn, extern, const, var, struct, or class after export"
            )

    def parse_type(self) -> TypeRef:
        if self.match("LBRACKET"):
            if self.match("STAR"):
                self.expect("RBRACKET")
                self.match("MUT")
                inner = self.parse_type()
                return TypeRef(f"[*]{inner.name}")
            self.expect("RBRACKET")
            self.match("MUT")
            inner = self.parse_type()
            return TypeRef(f"[]{inner.name}")
        if self.match("STAR"):
            self.match("MUT")
            inner = self.parse_type()
            return TypeRef(f"*{inner.name}")
        if self.cur().kind in ("IDENT", "VOID", "NEVER"):
            tok = self.cur()
            self.pos += 1
            name = tok.value
            if tok.kind == "IDENT" and self.match("DOT"):
                sub = self.expect("IDENT").value
                name = f"{name}.{sub}"
            return TypeRef(name)
        tok = self.cur()
        raise SyntaxError(f"{self.filename}:{tok.line}:{tok.col}: Expected type, got {tok.value!r}")

    def parse_const(self, exported: bool) -> ConstDecl:
        tok = self.expect("CONST")
        name = self.expect("IDENT").value
        self.expect("COLON")
        tref = self.parse_type()
        self.expect("EQ")
        val = self.parse_expr()
        self.expect("SEMI")
        return ConstDecl(name=name, type_ref=tref, value=val, exported=exported, line=tok.line)

    def parse_global_var(self, exported: bool) -> GlobalVarDecl:
        tok = self.expect("VAR")
        name = self.expect("IDENT").value
        self.expect("COLON")
        tref = self.parse_type()
        self.expect("EQ")
        val = self.parse_expr()
        self.expect("SEMI")
        return GlobalVarDecl(name=name, type_ref=tref, init=val, exported=exported, line=tok.line)

    def parse_extern_func(self, exported: bool, link_name: Optional[str]) -> FuncDecl:
        tok = self.expect("EXTERN")
        abi = "C"
        if self.cur().kind == "STRING":
            abi = decode_string_literal(self.expect("STRING").value).decode("utf-8")
        if self.match("LPAREN"):
            attr = self.expect("IDENT").value
            if attr != "link_name":
                raise SyntaxError(f"{self.filename}:{tok.line}: Unknown extern attribute {attr!r}")
            self.expect("EQ")
            link_name = decode_string_literal(self.expect("STRING").value).decode("utf-8")
            self.expect("RPAREN")
        self.expect("FN")
        name = self.expect("IDENT").value
        self.expect("LPAREN")
        params: List[Param] = []
        while self.cur().kind != "RPAREN":
            pname = self.expect("IDENT").value
            self.expect("COLON")
            ptype = self.parse_type()
            params.append(Param(name=pname, type_ref=ptype))
            if not self.match("COMMA"):
                break
        self.expect("RPAREN")
        ret_type = TypeRef("void")
        if self.match("ARROW"):
            ret_type = self.parse_type()
        self.expect("SEMI")
        return FuncDecl(
            name=name,
            params=params,
            ret_type=ret_type,
            body=[],
            exported=exported,
            link_name=link_name or name,
            is_extern=True,
            extern_abi=abi,
            line=tok.line,
        )

    def parse_type_decl(self, exported: bool) -> TypeDecl:
        tok = self.cur()
        kind = tok.value  # "struct" or "class"
        self.pos += 1
        name = self.expect("IDENT").value
        self.expect("LBRACE")

        fields: List[FieldDecl] = []
        methods: List[FuncDecl] = []

        while self.cur().kind != "RBRACE":
            if self.cur().kind in ("FN", "STATIC"):
                is_static = self.match("STATIC") is not None
                m = self.parse_func(
                    exported=exported,
                    link_name=None,
                    owner_type=name,
                    is_static=is_static,
                )
                methods.append(m)
            elif self.cur().kind == "IDENT":
                fname = self.expect("IDENT").value
                self.expect("COLON")
                ftype = self.parse_type()
                # Allow comma or semicolon separator between fields
                if not self.match("COMMA"):
                    self.match("SEMI")
                fields.append(FieldDecl(name=fname, type_ref=ftype))
            else:
                t = self.cur()
                raise SyntaxError(
                    f"{self.filename}:{t.line}:{t.col}: Unexpected token in {kind} '{name}': {t.value!r}"
                )

        self.expect("RBRACE")
        return TypeDecl(kind=kind, name=name, fields=fields, methods=methods, exported=exported, line=tok.line)

    def parse_func(
        self,
        exported: bool,
        link_name: Optional[str],
        owner_type: Optional[str] = None,
        is_static: bool = False,
    ) -> FuncDecl:
        naked = self.match("NAKED") is not None
        tok = self.expect("FN")
        name = self.expect("IDENT").value
        self.expect("LPAREN")
        params: List[Param] = []
        has_self = False

        if owner_type is not None and not is_static and self.match("SELF"):
            has_self = True
            self.match("COMMA")

        while self.cur().kind != "RPAREN":
            pname = self.expect("IDENT").value
            self.expect("COLON")
            ptype = self.parse_type()
            params.append(Param(name=pname, type_ref=ptype))
            if not self.match("COMMA"):
                break
        self.expect("RPAREN")
        ret_type = TypeRef("void")
        if self.match("ARROW"):
            ret_type = self.parse_type()
        body = self.parse_block()
        if naked:
            for s in body:
                if not isinstance(s, AsmStmt):
                    raise SyntaxError(
                        f"{self.filename}:{tok.line}: naked fn '{name}' may only contain asm blocks"
                    )
        return FuncDecl(
            name=name,
            params=params,
            ret_type=ret_type,
            body=body,
            exported=exported,
            naked=naked,
            link_name=link_name,
            is_static=is_static,
            has_self=has_self,
            owner_type=owner_type,
            line=tok.line,
        )

    def parse_block(self) -> List[Stmt]:
        self.expect("LBRACE")
        stmts: List[Stmt] = []
        while self.cur().kind != "RBRACE":
            stmts.append(self.parse_stmt())
        self.expect("RBRACE")
        return stmts

    def parse_stmt(self) -> Stmt:
        tok = self.cur()
        if tok.kind in ("LET", "VAR"):
            mutable = tok.kind == "VAR"
            self.pos += 1
            name = self.expect("IDENT").value
            self.expect("COLON")
            tref = self.parse_type()
            self.expect("EQ")
            init = self.parse_expr()
            self.expect("SEMI")
            return VarDeclStmt(name=name, mutable=mutable, type_ref=tref, init=init, line=tok.line)

        if tok.kind == "RETURN":
            self.pos += 1
            if self.match("SEMI"):
                return ReturnStmt(value=None, line=tok.line)
            val = self.parse_expr()
            self.expect("SEMI")
            return ReturnStmt(value=val, line=tok.line)

        if tok.kind == "IF":
            return self.parse_if()

        if tok.kind == "WHILE":
            self.pos += 1
            cond = self.parse_expr()
            body = self.parse_block()
            return WhileStmt(cond=cond, body=body, line=tok.line)

        if tok.kind == "BREAK":
            self.pos += 1
            self.expect("SEMI")
            return BreakStmt(line=tok.line)

        if tok.kind == "CONTINUE":
            self.pos += 1
            self.expect("SEMI")
            return ContinueStmt(line=tok.line)

        if tok.kind == "ASM":
            return self.parse_asm()

        # Field assignment: self.field = expr; or obj.field = expr;
        if (
            tok.kind in ("IDENT", "SELF")
            and self.peek(1).kind == "DOT"
            and self.peek(2).kind == "IDENT"
            and self.peek(3).kind == "EQ"
        ):
            target_name = tok.value
            self.pos += 1
            self.expect("DOT")
            field_name = self.expect("IDENT").value
            self.expect("EQ")
            val = self.parse_expr()
            self.expect("SEMI")
            return FieldAssignStmt(target_name=target_name, field_name=field_name, value=val, line=tok.line)

        # Simple variable assignment: x = expr;
        if tok.kind == "IDENT" and self.peek(1).kind == "EQ":
            name = self.expect("IDENT").value
            self.expect("EQ")
            val = self.parse_expr()
            self.expect("SEMI")
            return AssignStmt(name=name, value=val, line=tok.line)

        expr = self.parse_expr()
        self.expect("SEMI")
        return ExprStmt(expr=expr, line=tok.line)

    def parse_if(self) -> IfStmt:
        tok = self.expect("IF")
        cond = self.parse_expr()
        then_body = self.parse_block()
        else_body: Optional[List[Stmt]] = None
        if self.match("ELSE"):
            if self.cur().kind == "IF":
                else_body = [self.parse_if()]
            else:
                else_body = self.parse_block()
        return IfStmt(cond=cond, then_body=then_body, else_body=else_body, line=tok.line)

    def parse_asm(self) -> AsmStmt:
        tok = self.expect("ASM")
        volatile = self.match("VOLATILE") is not None
        self.expect("LBRACE")

        instructions: List[str] = []
        while self.cur().kind == "STRING":
            raw = self.expect("STRING").value
            instructions.append(decode_string_literal(raw).decode("utf-8"))
            self.match("COMMA")

        outputs: List[AsmOutput] = []
        inputs: List[AsmInput] = []
        clobbers: List[str] = []

        if self.match("COLON"):
            while self.cur().kind == "IDENT" and self.cur().value in ("out", "inout"):
                mode = self.cur().value
                self.pos += 1
                self.expect("LPAREN")
                reg = decode_string_literal(self.expect("STRING").value).decode("utf-8")
                self.expect("RPAREN")
                var_name = self.expect("IDENT").value
                outputs.append(AsmOutput(mode=mode, reg=reg, var_name=var_name))
                if not self.match("COMMA"):
                    break

        if self.match("COLON"):
            while self.cur().kind == "IDENT" and self.cur().value == "in":
                self.pos += 1
                self.expect("LPAREN")
                reg = decode_string_literal(self.expect("STRING").value).decode("utf-8")
                self.expect("RPAREN")
                expr = self.parse_expr()
                inputs.append(AsmInput(reg=reg, expr=expr))
                if not self.match("COMMA"):
                    break

        if self.match("COLON"):
            if self.cur().kind == "IDENT" and self.cur().value == "clobber":
                self.pos += 1
                self.expect("LPAREN")
                while self.cur().kind == "STRING":
                    clobbers.append(decode_string_literal(self.expect("STRING").value).decode("utf-8"))
                    if not self.match("COMMA"):
                        break
                self.expect("RPAREN")

        self.expect("RBRACE")
        self.match("SEMI")
        return AsmStmt(
            volatile=volatile,
            instructions=instructions,
            outputs=outputs,
            inputs=inputs,
            clobbers=clobbers,
            line=tok.line,
        )

    def parse_expr(self) -> Expr:
        return self.parse_logical_or()

    def parse_logical_or(self) -> Expr:
        expr = self.parse_logical_and()
        while self.cur().kind == "OROR":
            self.pos += 1
            right = self.parse_logical_and()
            expr = BinaryExpr(op="||", left=expr, right=right)
        return expr

    def parse_logical_and(self) -> Expr:
        expr = self.parse_bitwise()
        while self.cur().kind == "ANDAND":
            self.pos += 1
            right = self.parse_bitwise()
            expr = BinaryExpr(op="&&", left=expr, right=right)
        return expr

    def parse_bitwise(self) -> Expr:
        expr = self.parse_comparison()
        while self.cur().kind in ("AMP", "PIPE", "CARET"):
            op = self.cur().value
            self.pos += 1
            right = self.parse_comparison()
            expr = BinaryExpr(op=op, left=expr, right=right)
        return expr

    def parse_comparison(self) -> Expr:
        expr = self.parse_shift()
        while self.cur().kind in ("EQEQ", "NEQ", "LT", "LE", "GT", "GE"):
            op = self.cur().value
            self.pos += 1
            right = self.parse_shift()
            expr = BinaryExpr(op=op, left=expr, right=right)
        return expr

    def parse_shift(self) -> Expr:
        expr = self.parse_additive()
        while self.cur().kind in ("SHL", "SHR"):
            op = self.cur().value
            self.pos += 1
            right = self.parse_additive()
            expr = BinaryExpr(op=op, left=expr, right=right)
        return expr

    def parse_additive(self) -> Expr:
        expr = self.parse_multiplicative()
        while self.cur().kind in ("PLUS", "MINUS"):
            op = self.cur().value
            self.pos += 1
            right = self.parse_multiplicative()
            expr = BinaryExpr(op=op, left=expr, right=right)
        return expr

    def parse_multiplicative(self) -> Expr:
        expr = self.parse_cast()
        while self.cur().kind in ("STAR", "SLASH", "PERCENT"):
            op = self.cur().value
            self.pos += 1
            right = self.parse_cast()
            expr = BinaryExpr(op=op, left=expr, right=right)
        return expr

    def parse_cast(self) -> Expr:
        expr = self.parse_unary()
        while self.match("AS"):
            tref = self.parse_type()
            expr = CastExpr(expr=expr, target_type=tref)
        return expr

    def parse_unary(self) -> Expr:
        if self.match("MINUS"):
            return UnaryExpr(op="-", operand=self.parse_unary())
        if self.match("BANG"):
            return UnaryExpr(op="!", operand=self.parse_unary())
        return self.parse_postfix()

    def _looks_like_struct_init(self) -> bool:
        if self.cur().kind != "LBRACE":
            return False
        nxt = self.peek(1).kind
        if nxt == "RBRACE":
            return True
        if nxt == "IDENT" and self.peek(2).kind == "COLON":
            return True
        return False

    def parse_struct_init(self, type_name: str, namespace: Optional[str]) -> StructInitExpr:
        self.expect("LBRACE")
        inits: List[Tuple[str, Expr]] = []
        while self.cur().kind != "RBRACE":
            fname = self.expect("IDENT").value
            self.expect("COLON")
            fval = self.parse_expr()
            inits.append((fname, fval))
            if not self.match("COMMA"):
                break
        self.expect("RBRACE")
        return StructInitExpr(type_name=type_name, namespace=namespace, field_inits=inits)

    def parse_postfix(self) -> Expr:
        expr = self.parse_primary()
        while True:
            if self.match("DOT"):
                fname = self.expect("IDENT").value
                expr = FieldExpr(target=expr, field_name=fname)
            elif self.match("LPAREN"):
                args: List[Expr] = []
                while self.cur().kind != "RPAREN":
                    args.append(self.parse_expr())
                    if not self.match("COMMA"):
                        break
                self.expect("RPAREN")
                expr = CallExpr(callee=expr, args=args)
            elif self._looks_like_struct_init():
                if isinstance(expr, IdentExpr):
                    expr = self.parse_struct_init(expr.name, None)
                elif isinstance(expr, FieldExpr) and isinstance(expr.target, IdentExpr):
                    expr = self.parse_struct_init(expr.field_name, expr.target.name)
                else:
                    break
            else:
                break
        return expr

    def parse_primary(self) -> Expr:
        tok = self.cur()
        if tok.kind == "INT":
            self.pos += 1
            return IntLit(int(tok.value.replace("_", ""), 10))
        if tok.kind == "HEX":
            self.pos += 1
            return IntLit(int(tok.value.replace("_", ""), 16))
        if tok.kind == "STRING":
            self.pos += 1
            return StrLit(decode_string_literal(tok.value))
        if tok.kind == "CHAR":
            self.pos += 1
            return IntLit(decode_char_literal(tok.value))
        if tok.kind == "TRUE":
            self.pos += 1
            return BoolLit(True)
        if tok.kind == "FALSE":
            self.pos += 1
            return BoolLit(False)
        if tok.kind in ("IDENT", "SELF"):
            self.pos += 1
            return IdentExpr(tok.value)
        if self.match("LPAREN"):
            expr = self.parse_expr()
            self.expect("RPAREN")
            return expr
        raise SyntaxError(f"{self.filename}:{tok.line}:{tok.col}: Unexpected token in expression: {tok.value!r}")


# =============================================================================
# 4. Module Loader & Symbol Resolver (Zero Builtins!)
# =============================================================================

@dataclass
class ResolvedModule:
    abs_path: str
    mod_id: str
    ast: ModuleAST
    consts: Dict[str, Tuple[int, bool]] = field(default_factory=dict)
    globals: Dict[str, Tuple[int, bool, str]] = field(default_factory=dict)  # name -> (init_val, exported, asm_sym)
    funcs: Dict[str, Tuple[FuncDecl, str]] = field(default_factory=dict)
    types: Dict[str, TypeDecl] = field(default_factory=dict)
    method_syms: Dict[Tuple[str, str], Tuple[FuncDecl, str]] = field(default_factory=dict)
    imported_consts: Dict[str, int] = field(default_factory=dict)
    imported_globals: Dict[str, str] = field(default_factory=dict)  # alias -> asm_sym
    imported_funcs: Dict[str, Tuple[FuncDecl, str]] = field(default_factory=dict)
    imported_types: Dict[str, Tuple[TypeDecl, "ResolvedModule"]] = field(default_factory=dict)
    namespaces: Dict[str, "ResolvedModule"] = field(default_factory=dict)


def mangle_module_id(abs_path: str, base_root: str) -> str:
    rel = os.path.relpath(abs_path, base_root)
    rel = os.path.splitext(rel)[0]
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", rel)
    return cleaned.strip("_") or "mod"


def eval_const_expr(expr: Expr, const_env: Dict[str, int]) -> int:
    if isinstance(expr, IntLit):
        return expr.value
    if isinstance(expr, BoolLit):
        return 1 if expr.value else 0
    if isinstance(expr, IdentExpr):
        if expr.name in const_env:
            return const_env[expr.name]
        raise ValueError(f"Unknown constant '{expr.name}' in const expression")
    if isinstance(expr, UnaryExpr) and expr.op == "-":
        return -eval_const_expr(expr.operand, const_env)
    if isinstance(expr, BinaryExpr):
        l = eval_const_expr(expr.left, const_env)
        r = eval_const_expr(expr.right, const_env)
        if expr.op == "+":
            return l + r
        if expr.op == "-":
            return l - r
        if expr.op == "*":
            return l * r
    raise ValueError(f"Non-constant expression in const declaration: {expr}")


class ModuleLoader:
    def __init__(self, std_root: str, project_root: str, target: str):
        self.std_root = os.path.abspath(std_root)
        self.project_root = os.path.abspath(project_root)
        self.target = target
        self.loaded: Dict[str, ResolvedModule] = {}
        self.order: List[ResolvedModule] = []
        self.visiting: set = set()

    def resolve_import_path(self, importer_file: str, raw_path: str) -> str:
        if raw_path.startswith("./") or raw_path.startswith("../"):
            base = os.path.dirname(importer_file)
            candidate = os.path.abspath(os.path.join(base, raw_path))
        elif raw_path.startswith("std/"):
            candidate = os.path.abspath(os.path.join(self.std_root, raw_path[len("std/"):]))
        else:
            candidate = os.path.abspath(os.path.join(self.project_root, raw_path))

        if not candidate.endswith(".mirs") and os.path.exists(candidate + ".mirs"):
            candidate += ".mirs"
        if not os.path.exists(candidate):
            raise FileNotFoundError(f"Cannot resolve import '{raw_path}' from {importer_file} (tried {candidate})")
        return candidate

    def asm_symbol_name(self, mod_id: str, fn: FuncDecl) -> str:
        if fn.link_name:
            base = fn.link_name
        elif fn.owner_type:
            base = f"mirelia__{mod_id}__{fn.owner_type}__{fn.name}"
        else:
            base = f"mirelia__{mod_id}__{fn.name}"
        if self.target == "aarch64-macos":
            return base if base.startswith("_") else "_" + base
        return base

    def load(self, file_path: str) -> ResolvedModule:
        abs_path = os.path.abspath(file_path)
        if abs_path in self.loaded:
            return self.loaded[abs_path]
        if abs_path in self.visiting:
            raise RuntimeError(f"Circular module import detected involving {abs_path}")

        self.visiting.add(abs_path)
        with open(abs_path, "r", encoding="utf-8") as f:
            source = f.read()
        tokens = tokenize(source, abs_path)
        ast = Parser(tokens, abs_path).parse_module()

        mod_id = mangle_module_id(abs_path, self.project_root)
        rmod = ResolvedModule(abs_path=abs_path, mod_id=mod_id, ast=ast)

        for imp in ast.imports:
            dep_path = self.resolve_import_path(abs_path, imp.path)
            dep_mod = self.load(dep_path)
            if imp.namespace is not None:
                rmod.namespaces[imp.namespace] = dep_mod
            else:
                assert imp.items is not None
                for item in imp.items:
                    if item.name in dep_mod.consts:
                        val, is_exp = dep_mod.consts[item.name]
                        if not is_exp:
                            raise PermissionError(
                                f"{abs_path}:{imp.line}: Symbol '{item.name}' is private in '{imp.path}'"
                            )
                        rmod.imported_consts[item.alias] = val
                    elif item.name in dep_mod.globals:
                        _, is_exp, gsym = dep_mod.globals[item.name]
                        if not is_exp:
                            raise PermissionError(
                                f"{abs_path}:{imp.line}: Global '{item.name}' is private in '{imp.path}'"
                            )
                        rmod.imported_globals[item.alias] = gsym
                    elif item.name in dep_mod.funcs:
                        fdecl, fsym = dep_mod.funcs[item.name]
                        if not fdecl.exported:
                            raise PermissionError(
                                f"{abs_path}:{imp.line}: Function '{item.name}' is private in '{imp.path}'"
                            )
                        rmod.imported_funcs[item.alias] = (fdecl, fsym)
                    elif item.name in dep_mod.types:
                        tdecl = dep_mod.types[item.name]
                        if not tdecl.exported:
                            raise PermissionError(
                                f"{abs_path}:{imp.line}: Type '{item.name}' is private in '{imp.path}'"
                            )
                        rmod.imported_types[item.alias] = (tdecl, dep_mod)
                    else:
                        raise NameError(
                            f"{abs_path}:{imp.line}: Symbol '{item.name}' not found in module '{imp.path}'"
                        )

        const_env = dict(rmod.imported_consts)
        for c in ast.consts:
            val = eval_const_expr(c.value, const_env)
            rmod.consts[c.name] = (val, c.exported)
            const_env[c.name] = val

        for g in ast.globals:
            init_val = eval_const_expr(g.init, const_env)
            gsym_base = f"mirelia_g__{mod_id}__{g.name}"
            gsym = ("_" + gsym_base) if self.target == "aarch64-macos" else gsym_base
            rmod.globals[g.name] = (init_val, g.exported, gsym)

        for tdecl in ast.types:
            rmod.types[tdecl.name] = tdecl
            for m in tdecl.methods:
                sym = self.asm_symbol_name(mod_id, m)
                rmod.method_syms[(tdecl.name, m.name)] = (m, sym)

        for fn in ast.funcs:
            sym = self.asm_symbol_name(mod_id, fn)
            rmod.funcs[fn.name] = (fn, sym)

        self.visiting.remove(abs_path)
        self.loaded[abs_path] = rmod
        self.order.append(rmod)
        return rmod


# =============================================================================
# 5. Target Code Generators (aarch64-macos & x86_64-linux)
# =============================================================================

@dataclass
class LocalVar:
    name: str
    type_ref: TypeRef
    offset: int          # lowest address is fp - offset
    size: int = 8
    is_self_ptr: bool = False


class BaseCodegen:
    def __init__(self, modules: List[ResolvedModule]):
        self.modules = modules
        self.lines: List[str] = []
        self.strings: List[Tuple[str, bytes]] = []
        self.label_counter = 0
        self.loop_stack: List[Tuple[str, str]] = []  # (continue_lbl, break_lbl)

    def new_label(self, prefix: str = "L") -> str:
        self.label_counter += 1
        return f"{prefix}_{self.label_counter}"

    def add_string(self, raw: bytes) -> str:
        lbl = self.new_label("L_str")
        self.strings.append((lbl, raw))
        return lbl

    def emit(self, text: str = "") -> None:
        self.lines.append(text)

    def resolve_type_ref(self, mod: ResolvedModule, tref: TypeRef) -> Optional[Tuple[TypeDecl, ResolvedModule]]:
        name = tref.name
        if "." in name:
            ns, tname = name.split(".", 1)
            if ns in mod.namespaces and tname in mod.namespaces[ns].types:
                dep = mod.namespaces[ns]
                tdecl = dep.types[tname]
                if not tdecl.exported:
                    raise PermissionError(f"{mod.abs_path}: Type '{tname}' is private in '{ns}'")
                return tdecl, dep
            return None
        if name in mod.types:
            return mod.types[name], mod
        if name in mod.imported_types:
            return mod.imported_types[name]
        return None

    def resolve_type_name(
        self, mod: ResolvedModule, type_name: str, namespace: Optional[str] = None
    ) -> Optional[Tuple[TypeDecl, ResolvedModule]]:
        if namespace is not None:
            if namespace in mod.namespaces and type_name in mod.namespaces[namespace].types:
                dep = mod.namespaces[namespace]
                tdecl = dep.types[type_name]
                if not tdecl.exported:
                    raise PermissionError(f"{mod.abs_path}: Type '{type_name}' is private in '{namespace}'")
                return tdecl, dep
            return None
        if type_name in mod.types:
            return mod.types[type_name], mod
        if type_name in mod.imported_types:
            return mod.imported_types[type_name]
        return None

    def type_byte_size(self, mod: ResolvedModule, tref: TypeRef) -> int:
        if tref.is_slice():
            return 16
        res = self.resolve_type_ref(mod, tref)
        if res is not None:
            tdecl, owner_mod = res
            total = sum(self.type_byte_size(owner_mod, f.type_ref) for f in tdecl.fields)
            return max(total, 8)
        return 8

    def field_layout(self, owner_mod: ResolvedModule, tdecl: TypeDecl, field_name: str) -> Tuple[int, FieldDecl]:
        off = 0
        for f in tdecl.fields:
            if f.name == field_name:
                return off, f
            off += self.type_byte_size(owner_mod, f.type_ref)
        raise NameError(f"Type '{tdecl.name}' has no field '{field_name}'")

    def is_aggregate_type(self, mod: ResolvedModule, tref: TypeRef) -> bool:
        return self.resolve_type_ref(mod, tref) is not None

    def resolve_call(
        self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], callee: Expr
    ) -> Tuple[FuncDecl, str, Optional[LocalVar]]:
        """
        Returns (FuncDecl, asm_symbol, receiver_local_or_None).
        Supports:
          - fn(...)
          - ns.fn(...)
          - Type.static_method(...)
          - ns.Type.static_method(...)
          - obj.instance_method(...)
          - self.instance_method(...)
        """
        if isinstance(callee, IdentExpr):
            if callee.name in mod.funcs:
                fdecl, fsym = mod.funcs[callee.name]
                return fdecl, fsym, None
            if callee.name in mod.imported_funcs:
                fdecl, fsym = mod.imported_funcs[callee.name]
                return fdecl, fsym, None
            raise NameError(
                f"{mod.abs_path}: Undefined function '{callee.name}' "
                f"(Mirelia has zero builtin functions; did you forget to import it?)"
            )

        if isinstance(callee, FieldExpr):
            mname = callee.field_name
            tgt = callee.target

            # Case 1: Ident.member -> could be local var method, Type.static_method, or ns.fn
            if isinstance(tgt, IdentExpr):
                # 1a. Local variable (including `self`) -> instance method call
                if tgt.name in locals_map:
                    lv = locals_map[tgt.name]
                    tres = self.resolve_type_ref(mod, lv.type_ref)
                    if tres is None:
                        raise TypeError(f"{mod.abs_path}: Variable '{tgt.name}' has no methods")
                    tdecl, owner_mod = tres
                    key = (tdecl.name, mname)
                    if key not in owner_mod.method_syms:
                        raise NameError(f"{mod.abs_path}: Type '{tdecl.name}' has no method '{mname}'")
                    fdecl, fsym = owner_mod.method_syms[key]
                    if fdecl.is_static:
                        raise TypeError(f"{mod.abs_path}: '{tdecl.name}.{mname}' is static; call on type, not instance")
                    return fdecl, fsym, lv

                # 1b. Static method on local/imported type: Type.method(...)
                tres = self.resolve_type_name(mod, tgt.name)
                if tres is not None:
                    tdecl, owner_mod = tres
                    key = (tdecl.name, mname)
                    if key not in owner_mod.method_syms:
                        raise NameError(f"{mod.abs_path}: Type '{tdecl.name}' has no static method '{mname}'")
                    fdecl, fsym = owner_mod.method_syms[key]
                    return fdecl, fsym, None

                # 1c. Namespace function: ns.fn(...)
                if tgt.name in mod.namespaces:
                    dep = mod.namespaces[tgt.name]
                    if mname in dep.funcs:
                        fdecl, fsym = dep.funcs[mname]
                        if not fdecl.exported:
                            raise PermissionError(f"{mod.abs_path}: Function '{mname}' is private in '{tgt.name}'")
                        return fdecl, fsym, None
                    raise NameError(f"{mod.abs_path}: Function '{mname}' not found in namespace '{tgt.name}'")

            # Case 2: ns.Type.static_method(...)
            if isinstance(tgt, FieldExpr) and isinstance(tgt.target, IdentExpr):
                ns_name = tgt.target.name
                type_name = tgt.field_name
                if ns_name in mod.namespaces:
                    tres = self.resolve_type_name(mod, type_name, namespace=ns_name)
                    if tres is not None:
                        tdecl, owner_mod = tres
                        key = (tdecl.name, mname)
                        if key not in owner_mod.method_syms:
                            raise NameError(
                                f"{mod.abs_path}: Type '{ns_name}.{type_name}' has no method '{mname}'"
                            )
                        fdecl, fsym = owner_mod.method_syms[key]
                        return fdecl, fsym, None

        raise SyntaxError(f"{mod.abs_path}: Unsupported call target: {callee}")

    def collect_locals(self, mod: ResolvedModule, fn: FuncDecl) -> Tuple[Dict[str, LocalVar], int, Optional[int]]:
        locals_map: Dict[str, LocalVar] = {}
        offset = 0
        sret_offset: Optional[int] = None

        def alloc(name: str, tref: TypeRef, is_self_ptr: bool = False) -> LocalVar:
            nonlocal offset
            size = 8 if is_self_ptr else self.type_byte_size(mod, tref)
            offset += size
            lv = LocalVar(name=name, type_ref=tref, offset=offset, size=size, is_self_ptr=is_self_ptr)
            locals_map[name] = lv
            return lv

        if self.is_aggregate_type(mod, fn.ret_type):
            offset += 8
            sret_offset = offset

        if fn.has_self and fn.owner_type:
            alloc("self", TypeRef(fn.owner_type), is_self_ptr=True)

        for p in fn.params:
            alloc(p.name, p.type_ref)

        def walk(stmts: List[Stmt]) -> None:
            for s in stmts:
                if isinstance(s, VarDeclStmt):
                    alloc(s.name, s.type_ref)
                elif isinstance(s, IfStmt):
                    walk(s.then_body)
                    if s.else_body:
                        walk(s.else_body)
                elif isinstance(s, WhileStmt):
                    walk(s.body)

        walk(fn.body)
        frame_size = (offset + 15) & ~15
        return locals_map, frame_size, sret_offset


class AArch64MacOSCodegen(BaseCodegen):
    """Generates Apple ARM64 (Darwin) assembly with zero libc/runtime dependencies."""

    def generate(self) -> str:
        self.emit("// Generated by mireliac (target: aarch64-macos)")
        self.emit("// Zero-builtin, assembly-rooted Mirelia output")
        self.emit(".section __TEXT,__text,regular,pure_instructions")
        self.emit(".p2align 2")
        self.emit()

        for mod in self.modules:
            self.emit(f"// === Module: {mod.mod_id} ===")
            for tdecl in mod.ast.types:
                for m in tdecl.methods:
                    _, sym = mod.method_syms[(tdecl.name, m.name)]
                    self.gen_func(mod, m, sym)
            for fn in mod.ast.funcs:
                if fn.is_extern:
                    continue
                _, sym = mod.funcs[fn.name]
                self.gen_func(mod, fn, sym)

        has_globals = any(mod.globals for mod in self.modules)
        if has_globals:
            self.emit(".section __DATA,__data")
            self.emit(".p2align 3")
            for mod in self.modules:
                for gname, (init_val, is_exp, gsym) in mod.globals.items():
                    if is_exp:
                        self.emit(f".globl {gsym}")
                    self.emit(f"{gsym}:")
                    self.emit(f"    .quad {init_val}")
            self.emit()

        if self.strings:
            self.emit(".section __TEXT,__const")
            self.emit(".p2align 2")
            for lbl, raw in self.strings:
                self.emit(f"{lbl}:")
                if raw:
                    byte_list = ", ".join(str(b) for b in raw)
                    self.emit(f"    .byte {byte_list}")
                else:
                    self.emit("    .byte 0")
            self.emit()

        return "\n".join(self.lines) + "\n"

    def emit_mov_imm(self, reg: str, val: int) -> None:
        uval = val & 0xFFFFFFFFFFFFFFFF
        if uval <= 0xFFFF:
            self.emit(f"    mov {reg}, #{uval}")
            return
        first = True
        for shift in (0, 16, 32, 48):
            chunk = (uval >> shift) & 0xFFFF
            if chunk != 0 or (first and shift == 48):
                if first:
                    self.emit(f"    movz {reg}, #{chunk}, lsl #{shift}")
                    first = False
                else:
                    self.emit(f"    movk {reg}, #{chunk}, lsl #{shift}")

    def emit_ldr_fp(self, reg: str, offset: int) -> None:
        if offset <= 255:
            self.emit(f"    ldr {reg}, [x29, #-{offset}]")
        else:
            self.emit(f"    sub x13, x29, #{offset}")
            self.emit(f"    ldr {reg}, [x13]")

    def emit_str_fp(self, reg: str, offset: int) -> None:
        if offset <= 255:
            self.emit(f"    str {reg}, [x29, #-{offset}]")
        else:
            self.emit(f"    sub x13, x29, #{offset}")
            self.emit(f"    str {reg}, [x13]")

    def emit_copy_mem(self, dst_reg: str, src_reg: str, size: int) -> None:
        for off in range(0, size, 8):
            self.emit(f"    ldr x15, [{src_reg}, #{off}]")
            self.emit(f"    str x15, [{dst_reg}, #{off}]")

    def gen_func(self, mod: ResolvedModule, fn: FuncDecl, sym: str) -> None:
        if fn.exported or fn.link_name:
            self.emit(f".globl {sym}")
        self.emit(f"{sym}:")

        if fn.naked:
            for stmt in fn.body:
                assert isinstance(stmt, AsmStmt)
                for ins in stmt.instructions:
                    self.emit(f"    {ins}")
            self.emit()
            return

        locals_map, frame_size, sret_offset = self.collect_locals(mod, fn)
        epilogue_lbl = self.new_label(f"L_ret_{fn.name}")

        self.emit("    stp x29, x30, [sp, #-16]!")
        self.emit("    mov x29, sp")
        if frame_size > 0:
            self.emit(f"    sub sp, sp, #{frame_size}")

        if sret_offset is not None:
            self.emit_str_fp("x8", sret_offset)

        arg_reg = 0
        if fn.has_self:
            lv_self = locals_map["self"]
            self.emit_str_fp(f"x{arg_reg}", lv_self.offset)
            arg_reg += 1

        for p in fn.params:
            lv = locals_map[p.name]
            if p.type_ref.is_slice():
                self.emit_str_fp(f"x{arg_reg}", lv.offset)
                self.emit_str_fp(f"x{arg_reg + 1}", lv.offset - 8)
                arg_reg += 2
            elif self.is_aggregate_type(mod, p.type_ref):
                # Aggregate param passed by pointer in x{arg_reg}; copy into local stack slot
                self.emit(f"    sub x14, x29, #{lv.offset}")
                self.emit_copy_mem("x14", f"x{arg_reg}", lv.size)
                arg_reg += 1
            else:
                self.emit_str_fp(f"x{arg_reg}", lv.offset)
                arg_reg += 1

        for stmt in fn.body:
            self.gen_stmt(mod, locals_map, stmt, epilogue_lbl, sret_offset)

        self.emit(f"{epilogue_lbl}:")
        if frame_size > 0:
            self.emit("    mov sp, x29")
        self.emit("    ldp x29, x30, [sp], #16")
        self.emit("    ret")
        self.emit()

    def gen_aggregate_into(
        self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], expr: Expr, dst_ptr_on_stack_reg: str = "x8"
    ) -> None:
        """
        Evaluates an aggregate expression (StructInitExpr, CallExpr returning struct/class,
        or IdentExpr of struct/class type) directly into the memory pointed to by `dst_ptr_on_stack_reg`.
        """
        if isinstance(expr, StructInitExpr):
            tres = self.resolve_type_name(mod, expr.type_name, expr.namespace)
            if tres is None:
                raise NameError(f"{mod.abs_path}: Unknown type '{expr.type_name}'")
            tdecl, owner_mod = tres
            # Save destination pointer on stack across field evaluations
            self.emit(f"    str {dst_ptr_on_stack_reg}, [sp, #-16]!")
            for fname, fexpr in expr.field_inits:
                foff, fdecl = self.field_layout(owner_mod, tdecl, fname)
                self.gen_expr(mod, locals_map, fexpr)
                self.emit("    ldr x14, [sp]")
                if fdecl.type_ref.is_slice():
                    self.emit(f"    str x0, [x14, #{foff}]")
                    self.emit(f"    str x1, [x14, #{foff + 8}]")
                else:
                    self.emit(f"    str x0, [x14, #{foff}]")
            self.emit(f"    ldr {dst_ptr_on_stack_reg}, [sp], #16")
            return

        if isinstance(expr, CallExpr):
            # Call with x8 = destination pointer
            if dst_ptr_on_stack_reg != "x8":
                self.emit(f"    mov x8, {dst_ptr_on_stack_reg}")
            self.emit("    str x8, [sp, #-16]!")
            self.gen_call_expr(mod, locals_map, expr, sret_saved_on_stack=True)
            self.emit("    add sp, sp, #16")
            return

        if isinstance(expr, IdentExpr) and expr.name in locals_map:
            lv = locals_map[expr.name]
            if lv.is_self_ptr:
                self.emit_ldr_fp("x14", lv.offset)
            else:
                self.emit(f"    sub x14, x29, #{lv.offset}")
            size = self.type_byte_size(mod, lv.type_ref)
            self.emit_copy_mem(dst_ptr_on_stack_reg, "x14", size)
            return

        raise NotImplementedError(f"{mod.abs_path}: Unsupported aggregate expression: {expr}")

    def gen_stmt(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        stmt: Stmt,
        epilogue_lbl: str,
        sret_offset: Optional[int],
    ) -> None:
        if isinstance(stmt, VarDeclStmt):
            lv = locals_map[stmt.name]
            if self.is_aggregate_type(mod, lv.type_ref):
                self.emit(f"    sub x8, x29, #{lv.offset}")
                self.gen_aggregate_into(mod, locals_map, stmt.init, "x8")
            elif lv.type_ref.is_slice():
                self.gen_expr(mod, locals_map, stmt.init)
                self.emit_str_fp("x0", lv.offset)
                self.emit_str_fp("x1", lv.offset - 8)
            else:
                self.gen_expr(mod, locals_map, stmt.init)
                self.emit_str_fp("x0", lv.offset)
            return

        if isinstance(stmt, AssignStmt):
            if stmt.name in locals_map:
                lv = locals_map[stmt.name]
                if self.is_aggregate_type(mod, lv.type_ref):
                    self.emit(f"    sub x8, x29, #{lv.offset}")
                    self.gen_aggregate_into(mod, locals_map, stmt.value, "x8")
                elif lv.type_ref.is_slice():
                    self.gen_expr(mod, locals_map, stmt.value)
                    self.emit_str_fp("x0", lv.offset)
                    self.emit_str_fp("x1", lv.offset - 8)
                else:
                    self.gen_expr(mod, locals_map, stmt.value)
                    self.emit_str_fp("x0", lv.offset)
                return
            gsym = None
            if stmt.name in mod.globals:
                gsym = mod.globals[stmt.name][2]
            elif stmt.name in mod.imported_globals:
                gsym = mod.imported_globals[stmt.name]
            if gsym is not None:
                self.gen_expr(mod, locals_map, stmt.value)
                self.emit(f"    adrp x14, {gsym}@PAGE")
                self.emit(f"    str x0, [x14, {gsym}@PAGEOFF]")
                return
            raise NameError(f"{mod.abs_path}:{stmt.line}: Unknown variable '{stmt.name}'")

        if isinstance(stmt, FieldAssignStmt):
            if stmt.target_name not in locals_map:
                raise NameError(f"{mod.abs_path}:{stmt.line}: Unknown variable '{stmt.target_name}'")
            lv = locals_map[stmt.target_name]
            tres = self.resolve_type_ref(mod, lv.type_ref)
            if tres is None:
                raise TypeError(f"{mod.abs_path}:{stmt.line}: '{stmt.target_name}' is not a struct/class")
            tdecl, owner_mod = tres
            foff, fdecl = self.field_layout(owner_mod, tdecl, stmt.field_name)
            self.gen_expr(mod, locals_map, stmt.value)
            if lv.is_self_ptr:
                self.emit_ldr_fp("x14", lv.offset)
            else:
                self.emit(f"    sub x14, x29, #{lv.offset}")
            if fdecl.type_ref.is_slice():
                self.emit(f"    str x0, [x14, #{foff}]")
                self.emit(f"    str x1, [x14, #{foff + 8}]")
            else:
                self.emit(f"    str x0, [x14, #{foff}]")
            return

        if isinstance(stmt, ReturnStmt):
            if stmt.value is not None:
                if sret_offset is not None:
                    self.emit_ldr_fp("x8", sret_offset)
                    self.gen_aggregate_into(mod, locals_map, stmt.value, "x8")
                else:
                    self.gen_expr(mod, locals_map, stmt.value)
            self.emit(f"    b {epilogue_lbl}")
            return

        if isinstance(stmt, IfStmt):
            else_lbl = self.new_label("L_else")
            end_lbl = self.new_label("L_endif")
            self.gen_expr(mod, locals_map, stmt.cond)
            self.emit(f"    cbz x0, {else_lbl}")
            for s in stmt.then_body:
                self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"    b {end_lbl}")
            self.emit(f"{else_lbl}:")
            if stmt.else_body:
                for s in stmt.else_body:
                    self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"{end_lbl}:")
            return

        if isinstance(stmt, WhileStmt):
            cond_lbl = self.new_label("L_while_cond")
            end_lbl = self.new_label("L_while_end")
            self.loop_stack.append((cond_lbl, end_lbl))
            self.emit(f"{cond_lbl}:")
            self.gen_expr(mod, locals_map, stmt.cond)
            self.emit(f"    cbz x0, {end_lbl}")
            for s in stmt.body:
                self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"    b {cond_lbl}")
            self.emit(f"{end_lbl}:")
            self.loop_stack.pop()
            return

        if isinstance(stmt, BreakStmt):
            if not self.loop_stack:
                raise SyntaxError(f"{mod.abs_path}:{stmt.line}: 'break' outside of loop")
            self.emit(f"    b {self.loop_stack[-1][1]}")
            return

        if isinstance(stmt, ContinueStmt):
            if not self.loop_stack:
                raise SyntaxError(f"{mod.abs_path}:{stmt.line}: 'continue' outside of loop")
            self.emit(f"    b {self.loop_stack[-1][0]}")
            return

        if isinstance(stmt, ExprStmt):
            if isinstance(stmt.expr, CallExpr):
                fdecl, _, _ = self.resolve_call(mod, locals_map, stmt.expr.callee)
                if self.is_aggregate_type(mod, fdecl.ret_type):
                    sz = (self.type_byte_size(mod, fdecl.ret_type) + 15) & ~15
                    self.emit(f"    sub sp, sp, #{sz}")
                    self.emit("    mov x8, sp")
                    self.gen_aggregate_into(mod, locals_map, stmt.expr, "x8")
                    self.emit(f"    add sp, sp, #{sz}")
                    return
            self.gen_expr(mod, locals_map, stmt.expr)
            return

        if isinstance(stmt, AsmStmt):
            self.gen_asm_stmt(mod, locals_map, stmt)
            return

        raise NotImplementedError(f"Unsupported statement: {stmt}")

    def gen_asm_stmt(self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], stmt: AsmStmt) -> None:
        self.emit("    // --- inline asm block ---")
        pending_loads: List[str] = []
        for out_op in stmt.outputs:
            if out_op.mode == "inout":
                lv = locals_map[out_op.var_name]
                self.emit_ldr_fp("x0", lv.offset)
                self.emit("    str x0, [sp, #-16]!")
                pending_loads.append(out_op.reg)

        for in_op in stmt.inputs:
            self.gen_expr(mod, locals_map, in_op.expr)
            self.emit("    str x0, [sp, #-16]!")
            pending_loads.append(in_op.reg)

        for reg in reversed(pending_loads):
            self.emit(f"    ldr {reg}, [sp], #16")

        for ins in stmt.instructions:
            self.emit(f"    {ins}")

        for out_op in stmt.outputs:
            if out_op.var_name not in locals_map:
                raise NameError(f"{mod.abs_path}:{stmt.line}: Unknown asm output variable '{out_op.var_name}'")
            lv = locals_map[out_op.var_name]
            self.emit_str_fp(out_op.reg, lv.offset)
        self.emit("    // --- end inline asm ---")

    def gen_call_expr(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        expr: CallExpr,
        sret_saved_on_stack: bool = False,
    ) -> None:
        fdecl, fsym, recv_lv = self.resolve_call(mod, locals_map, expr.callee)
        if len(expr.args) != len(fdecl.params):
            raise TypeError(
                f"{mod.abs_path}: Function '{fdecl.name}' expects {len(fdecl.params)} args, got {len(expr.args)}"
            )

        pushed_regs: List[str] = []
        reg_idx = 0

        if recv_lv is not None:
            if recv_lv.is_self_ptr:
                self.emit_ldr_fp("x0", recv_lv.offset)
            else:
                self.emit(f"    sub x0, x29, #{recv_lv.offset}")
            self.emit("    str x0, [sp, #-16]!")
            pushed_regs.append(f"x{reg_idx}")
            reg_idx += 1

        for arg, param in zip(expr.args, fdecl.params):
            if param.type_ref.is_slice():
                self.gen_expr(mod, locals_map, arg)
                self.emit("    str x0, [sp, #-16]!")
                pushed_regs.append(f"x{reg_idx}")
                self.emit("    str x1, [sp, #-16]!")
                pushed_regs.append(f"x{reg_idx + 1}")
                reg_idx += 2
            elif self.is_aggregate_type(mod, param.type_ref):
                # Pass address of aggregate variable
                if isinstance(arg, IdentExpr) and arg.name in locals_map:
                    alv = locals_map[arg.name]
                    if alv.is_self_ptr:
                        self.emit_ldr_fp("x0", alv.offset)
                    else:
                        self.emit(f"    sub x0, x29, #{alv.offset}")
                    self.emit("    str x0, [sp, #-16]!")
                    pushed_regs.append(f"x{reg_idx}")
                    reg_idx += 1
                else:
                    raise NotImplementedError(f"{mod.abs_path}: Pass aggregate variable by name")
            else:
                self.gen_expr(mod, locals_map, arg)
                self.emit("    str x0, [sp, #-16]!")
                pushed_regs.append(f"x{reg_idx}")
                reg_idx += 1

        for r in reversed(pushed_regs):
            self.emit(f"    ldr {r}, [sp], #16")

        if sret_saved_on_stack:
            self.emit("    ldr x8, [sp]")

        self.emit(f"    bl {fsym}")

    def gen_expr(self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], expr: Expr) -> None:
        if isinstance(expr, IntLit):
            self.emit_mov_imm("x0", expr.value)
            return

        if isinstance(expr, BoolLit):
            self.emit(f"    mov x0, #{1 if expr.value else 0}")
            return

        if isinstance(expr, StrLit):
            lbl = self.add_string(expr.raw_bytes)
            self.emit(f"    adrp x0, {lbl}@PAGE")
            self.emit(f"    add x0, x0, {lbl}@PAGEOFF")
            self.emit_mov_imm("x1", len(expr.raw_bytes))
            return

        if isinstance(expr, IdentExpr):
            if expr.name in locals_map:
                lv = locals_map[expr.name]
                if lv.type_ref.is_slice():
                    self.emit_ldr_fp("x0", lv.offset)
                    self.emit_ldr_fp("x1", lv.offset - 8)
                else:
                    self.emit_ldr_fp("x0", lv.offset)
                return
            if expr.name in mod.consts:
                self.emit_mov_imm("x0", mod.consts[expr.name][0])
                return
            if expr.name in mod.imported_consts:
                self.emit_mov_imm("x0", mod.imported_consts[expr.name])
                return
            if expr.name in mod.globals:
                gsym = mod.globals[expr.name][2]
                self.emit(f"    adrp x14, {gsym}@PAGE")
                self.emit(f"    ldr x0, [x14, {gsym}@PAGEOFF]")
                return
            if expr.name in mod.imported_globals:
                gsym = mod.imported_globals[expr.name]
                self.emit(f"    adrp x14, {gsym}@PAGE")
                self.emit(f"    ldr x0, [x14, {gsym}@PAGEOFF]")
                return
            raise NameError(f"{mod.abs_path}: Undefined identifier '{expr.name}'")

        if isinstance(expr, FieldExpr):
            # 1. Namespace constant: ns.CONST
            if isinstance(expr.target, IdentExpr) and expr.target.name in mod.namespaces:
                dep = mod.namespaces[expr.target.name]
                if expr.field_name in dep.consts:
                    val, is_exp = dep.consts[expr.field_name]
                    if not is_exp:
                        raise PermissionError(
                            f"{mod.abs_path}: Constant '{expr.field_name}' is private in '{expr.target.name}'"
                        )
                    self.emit_mov_imm("x0", val)
                    return
                raise NameError(f"{mod.abs_path}: Constant '{expr.field_name}' not found in '{expr.target.name}'")

            # 2. Type.size compile-time property
            if isinstance(expr.target, IdentExpr) and expr.field_name == "size":
                tres = self.resolve_type_name(mod, expr.target.name)
                if tres is not None:
                    sz = self.type_byte_size(mod, TypeRef(expr.target.name))
                    self.emit_mov_imm("x0", sz)
                    return

            # 3. Struct / Class instance field access: obj.field or self.field
            if isinstance(expr.target, IdentExpr) and expr.target.name in locals_map:
                lv = locals_map[expr.target.name]
                tres = self.resolve_type_ref(mod, lv.type_ref)
                if tres is not None:
                    tdecl, owner_mod = tres
                    foff, fdecl = self.field_layout(owner_mod, tdecl, expr.field_name)
                    if lv.is_self_ptr:
                        self.emit_ldr_fp("x14", lv.offset)
                    else:
                        self.emit(f"    sub x14, x29, #{lv.offset}")
                    if fdecl.type_ref.is_slice():
                        self.emit(f"    ldr x0, [x14, #{foff}]")
                        self.emit(f"    ldr x1, [x14, #{foff + 8}]")
                    else:
                        self.emit(f"    ldr x0, [x14, #{foff}]")
                    return

            # 4. Slice .ptr or .len
            if expr.field_name in ("ptr", "len"):
                self.gen_expr(mod, locals_map, expr.target)
                if expr.field_name == "len":
                    self.emit("    mov x0, x1")
                return
            raise SyntaxError(f"{mod.abs_path}: Unsupported field access '.{expr.field_name}'")

        if isinstance(expr, CastExpr):
            self.gen_expr(mod, locals_map, expr.expr)
            return

        if isinstance(expr, UnaryExpr):
            self.gen_expr(mod, locals_map, expr.operand)
            if expr.op == "-":
                self.emit("    neg x0, x0")
            elif expr.op == "!":
                self.emit("    cmp x0, #0")
                self.emit("    cset x0, eq")
            return

        if isinstance(expr, BinaryExpr):
            self.gen_expr(mod, locals_map, expr.left)
            self.emit("    str x0, [sp, #-16]!")
            self.gen_expr(mod, locals_map, expr.right)
            self.emit("    mov x1, x0")
            self.emit("    ldr x0, [sp], #16")
            if expr.op == "+":
                self.emit("    add x0, x0, x1")
            elif expr.op == "-":
                self.emit("    sub x0, x0, x1")
            elif expr.op == "*":
                self.emit("    mul x0, x0, x1")
            elif expr.op == "/":
                self.emit("    sdiv x0, x0, x1")
            elif expr.op == "%":
                self.emit("    sdiv x2, x0, x1")
                self.emit("    msub x0, x2, x1, x0")
            elif expr.op == "&":
                self.emit("    and x0, x0, x1")
            elif expr.op == "|":
                self.emit("    orr x0, x0, x1")
            elif expr.op == "^":
                self.emit("    eor x0, x0, x1")
            elif expr.op == "<<":
                self.emit("    lsl x0, x0, x1")
            elif expr.op == ">>":
                self.emit("    asr x0, x0, x1")
            elif expr.op == "&&":
                self.emit("    cmp x0, #0")
                self.emit("    cset x0, ne")
                self.emit("    cmp x1, #0")
                self.emit("    cset x1, ne")
                self.emit("    and x0, x0, x1")
            elif expr.op == "||":
                self.emit("    orr x0, x0, x1")
                self.emit("    cmp x0, #0")
                self.emit("    cset x0, ne")
            elif expr.op in ("==", "!=", "<", "<=", ">", ">="):
                cond_map = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
                self.emit("    cmp x0, x1")
                self.emit(f"    cset x0, {cond_map[expr.op]}")
            return

        if isinstance(expr, CallExpr):
            self.gen_call_expr(mod, locals_map, expr, sret_saved_on_stack=False)
            return

        raise NotImplementedError(f"Unsupported expression: {expr}")


class X86_64LinuxCodegen(BaseCodegen):
    """Generates Linux x86_64 ELF (Intel syntax) assembly."""

    ARG_REGS = ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]

    def generate(self) -> str:
        self.emit("# Generated by mireliac (target: x86_64-linux)")
        self.emit("# Zero-builtin, assembly-rooted Mirelia output")
        self.emit(".intel_syntax noprefix")
        self.emit(".section .text")
        self.emit()

        for mod in self.modules:
            self.emit(f"# === Module: {mod.mod_id} ===")
            for tdecl in mod.ast.types:
                for m in tdecl.methods:
                    _, sym = mod.method_syms[(tdecl.name, m.name)]
                    self.gen_func(mod, m, sym)
            for fn in mod.ast.funcs:
                if fn.is_extern:
                    continue
                _, sym = mod.funcs[fn.name]
                self.gen_func(mod, fn, sym)

        has_globals = any(mod.globals for mod in self.modules)
        if has_globals:
            self.emit(".section .data")
            for mod in self.modules:
                for gname, (init_val, is_exp, gsym) in mod.globals.items():
                    if is_exp:
                        self.emit(f".globl {gsym}")
                    self.emit(f"{gsym}:")
                    self.emit(f"    .quad {init_val}")
            self.emit()

        if self.strings:
            self.emit(".section .rodata")
            for lbl, raw in self.strings:
                self.emit(f"{lbl}:")
                if raw:
                    byte_list = ", ".join(str(b) for b in raw)
                    self.emit(f"    .byte {byte_list}")
                else:
                    self.emit("    .byte 0")
            self.emit()

        return "\n".join(self.lines) + "\n"

    def emit_ldr_fp(self, reg: str, offset: int) -> None:
        if offset <= 255:
            self.emit(f"    ldr {reg}, [x29, #-{offset}]")
        else:
            self.emit(f"    sub x13, x29, #{offset}")
            self.emit(f"    ldr {reg}, [x13]")

    def emit_str_fp(self, reg: str, offset: int) -> None:
        if offset <= 255:
            self.emit(f"    str {reg}, [x29, #-{offset}]")
        else:
            self.emit(f"    sub x13, x29, #{offset}")
            self.emit(f"    str {reg}, [x13]")

    def emit_copy_mem(self, dst_reg: str, src_reg: str, size: int) -> None:
        for off in range(0, size, 8):
            self.emit(f"    mov r11, [{src_reg} + {off}]")
            self.emit(f"    mov [{dst_reg} + {off}], r11")

    def gen_func(self, mod: ResolvedModule, fn: FuncDecl, sym: str) -> None:
        if fn.exported or fn.link_name:
            self.emit(f".globl {sym}")
        self.emit(f"{sym}:")

        if fn.naked:
            for stmt in fn.body:
                assert isinstance(stmt, AsmStmt)
                for ins in stmt.instructions:
                    self.emit(f"    {ins}")
            self.emit()
            return

        locals_map, frame_size, sret_offset = self.collect_locals(mod, fn)
        epilogue_lbl = self.new_label(f"L_ret_{fn.name}")

        self.emit("    push rbp")
        self.emit("    mov rbp, rsp")
        if frame_size > 0:
            self.emit(f"    sub rsp, {frame_size}")

        if sret_offset is not None:
            self.emit(f"    mov [rbp - {sret_offset}], r10")

        arg_idx = 0
        if fn.has_self:
            lv_self = locals_map["self"]
            self.emit(f"    mov [rbp - {lv_self.offset}], {self.ARG_REGS[arg_idx]}")
            arg_idx += 1

        for p in fn.params:
            lv = locals_map[p.name]
            if p.type_ref.is_slice():
                if arg_idx + 1 < len(self.ARG_REGS):
                    self.emit(f"    mov [rbp - {lv.offset}], {self.ARG_REGS[arg_idx]}")
                    self.emit(f"    mov [rbp - {lv.offset - 8}], {self.ARG_REGS[arg_idx + 1]}")
                else:
                    stack_off = 16 + (arg_idx - len(self.ARG_REGS)) * 8
                    self.emit(f"    mov rax, [rbp + {stack_off}]")
                    self.emit(f"    mov [rbp - {lv.offset}], rax")
                    self.emit(f"    mov rax, [rbp + {stack_off + 8}]")
                    self.emit(f"    mov [rbp - {lv.offset - 8}], rax")
                arg_idx += 2
            elif self.is_aggregate_type(mod, p.type_ref):
                src_reg = self.ARG_REGS[arg_idx] if arg_idx < len(self.ARG_REGS) else "rax"
                if arg_idx >= len(self.ARG_REGS):
                    stack_off = 16 + (arg_idx - len(self.ARG_REGS)) * 8
                    self.emit(f"    mov rax, [rbp + {stack_off}]")
                self.emit(f"    lea r10, [rbp - {lv.offset}]")
                self.emit_copy_mem("r10", src_reg, lv.size)
                arg_idx += 1
            else:
                if arg_idx < len(self.ARG_REGS):
                    self.emit(f"    mov [rbp - {lv.offset}], {self.ARG_REGS[arg_idx]}")
                else:
                    stack_off = 16 + (arg_idx - len(self.ARG_REGS)) * 8
                    self.emit(f"    mov rax, [rbp + {stack_off}]")
                    self.emit(f"    mov [rbp - {lv.offset}], rax")
                arg_idx += 1

        for stmt in fn.body:
            self.gen_stmt(mod, locals_map, stmt, epilogue_lbl, sret_offset)

        self.emit(f"{epilogue_lbl}:")
        self.emit("    mov rsp, rbp")
        self.emit("    pop rbp")
        self.emit("    ret")
        self.emit()

    def gen_aggregate_into(
        self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], expr: Expr, dst_reg: str = "r10"
    ) -> None:
        if isinstance(expr, StructInitExpr):
            tres = self.resolve_type_name(mod, expr.type_name, expr.namespace)
            assert tres is not None
            tdecl, owner_mod = tres
            self.emit(f"    push {dst_reg}")
            for fname, fexpr in expr.field_inits:
                foff, fdecl = self.field_layout(owner_mod, tdecl, fname)
                self.gen_expr(mod, locals_map, fexpr)
                self.emit("    mov r11, [rsp]")
                if fdecl.type_ref.is_slice():
                    self.emit(f"    mov [r11 + {foff}], rax")
                    self.emit(f"    mov [r11 + {foff + 8}], rdx")
                else:
                    self.emit(f"    mov [r11 + {foff}], rax")
            self.emit(f"    pop {dst_reg}")
            return

        if isinstance(expr, CallExpr):
            if dst_reg != "r10":
                self.emit(f"    mov r10, {dst_reg}")
            self.emit("    push r10")
            self.gen_call_expr(mod, locals_map, expr, sret_saved_on_stack=True)
            self.emit("    add rsp, 8")
            return

        if isinstance(expr, IdentExpr) and expr.name in locals_map:
            lv = locals_map[expr.name]
            if lv.is_self_ptr:
                self.emit(f"    mov rcx, [rbp - {lv.offset}]")
            else:
                self.emit(f"    lea rcx, [rbp - {lv.offset}]")
            size = self.type_byte_size(mod, lv.type_ref)
            self.emit_copy_mem(dst_reg, "rcx", size)
            return

    def gen_stmt(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        stmt: Stmt,
        epilogue_lbl: str,
        sret_offset: Optional[int],
    ) -> None:
        if isinstance(stmt, VarDeclStmt):
            lv = locals_map[stmt.name]
            if self.is_aggregate_type(mod, lv.type_ref):
                self.emit(f"    lea r10, [rbp - {lv.offset}]")
                self.gen_aggregate_into(mod, locals_map, stmt.init, "r10")
            elif lv.type_ref.is_slice():
                self.gen_expr(mod, locals_map, stmt.init)
                self.emit(f"    mov [rbp - {lv.offset}], rax")
                self.emit(f"    mov [rbp - {lv.offset - 8}], rdx")
            else:
                self.gen_expr(mod, locals_map, stmt.init)
                self.emit(f"    mov [rbp - {lv.offset}], rax")
            return

        if isinstance(stmt, AssignStmt):
            lv = locals_map[stmt.name]
            if self.is_aggregate_type(mod, lv.type_ref):
                self.emit(f"    lea r10, [rbp - {lv.offset}]")
                self.gen_aggregate_into(mod, locals_map, stmt.value, "r10")
            elif lv.type_ref.is_slice():
                self.gen_expr(mod, locals_map, stmt.value)
                self.emit(f"    mov [rbp - {lv.offset}], rax")
                self.emit(f"    mov [rbp - {lv.offset - 8}], rdx")
            else:
                self.gen_expr(mod, locals_map, stmt.value)
                self.emit(f"    mov [rbp - {lv.offset}], rax")
            return

        if isinstance(stmt, FieldAssignStmt):
            lv = locals_map[stmt.target_name]
            tres = self.resolve_type_ref(mod, lv.type_ref)
            assert tres is not None
            tdecl, owner_mod = tres
            foff, fdecl = self.field_layout(owner_mod, tdecl, stmt.field_name)
            self.gen_expr(mod, locals_map, stmt.value)
            if lv.is_self_ptr:
                self.emit(f"    mov r11, [rbp - {lv.offset}]")
            else:
                self.emit(f"    lea r11, [rbp - {lv.offset}]")
            if fdecl.type_ref.is_slice():
                self.emit(f"    mov [r11 + {foff}], rax")
                self.emit(f"    mov [r11 + {foff + 8}], rdx")
            else:
                self.emit(f"    mov [r11 + {foff}], rax")
            return

        if isinstance(stmt, ReturnStmt):
            if stmt.value is not None:
                if sret_offset is not None:
                    self.emit(f"    mov r10, [rbp - {sret_offset}]")
                    self.gen_aggregate_into(mod, locals_map, stmt.value, "r10")
                else:
                    self.gen_expr(mod, locals_map, stmt.value)
            self.emit(f"    jmp {epilogue_lbl}")
            return

        if isinstance(stmt, IfStmt):
            else_lbl = self.new_label("L_else")
            end_lbl = self.new_label("L_endif")
            self.gen_expr(mod, locals_map, stmt.cond)
            self.emit("    test rax, rax")
            self.emit(f"    jz {else_lbl}")
            for s in stmt.then_body:
                self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"    jmp {end_lbl}")
            self.emit(f"{else_lbl}:")
            if stmt.else_body:
                for s in stmt.else_body:
                    self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"{end_lbl}:")
            return

        if isinstance(stmt, WhileStmt):
            cond_lbl = self.new_label("L_while_cond")
            end_lbl = self.new_label("L_while_end")
            self.emit(f"{cond_lbl}:")
            self.gen_expr(mod, locals_map, stmt.cond)
            self.emit("    test rax, rax")
            self.emit(f"    jz {end_lbl}")
            for s in stmt.body:
                self.gen_stmt(mod, locals_map, s, epilogue_lbl, sret_offset)
            self.emit(f"    jmp {cond_lbl}")
            self.emit(f"{end_lbl}:")
            return

        if isinstance(stmt, ExprStmt):
            self.gen_expr(mod, locals_map, stmt.expr)
            return

        if isinstance(stmt, AsmStmt):
            self.emit("    # --- inline asm block ---")
            pending_loads: List[str] = []
            for out_op in stmt.outputs:
                if out_op.mode == "inout":
                    lv = locals_map[out_op.var_name]
                    self.emit(f"    mov rax, [rbp - {lv.offset}]")
                    self.emit("    push rax")
                    pending_loads.append(out_op.reg)
            for in_op in stmt.inputs:
                self.gen_expr(mod, locals_map, in_op.expr)
                self.emit("    push rax")
                pending_loads.append(in_op.reg)
            for reg in reversed(pending_loads):
                self.emit(f"    pop {reg}")
            for ins in stmt.instructions:
                self.emit(f"    {ins}")
            for out_op in stmt.outputs:
                lv = locals_map[out_op.var_name]
                self.emit(f"    mov [rbp - {lv.offset}], {out_op.reg}")
            self.emit("    # --- end inline asm ---")
            return

    def gen_call_expr(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        expr: CallExpr,
        sret_saved_on_stack: bool = False,
    ) -> None:
        fdecl, fsym, recv_lv = self.resolve_call(mod, locals_map, expr.callee)
        reg_args: List[Tuple[Optional[Expr], bool, Optional[LocalVar]]] = []
        stack_args: List[Tuple[Expr, bool]] = []
        slot = 0

        if recv_lv is not None:
            reg_args.append((None, False, recv_lv))
            slot += 1

        for arg, param in zip(expr.args, fdecl.params):
            is_sl = param.type_ref.is_slice()
            need = 2 if is_sl else 1
            if slot + need <= len(self.ARG_REGS):
                reg_args.append((arg, is_sl, None))
            else:
                stack_args.append((arg, is_sl))
            slot += need

        extra_stack_words = 0
        for arg, is_sl in reversed(stack_args):
            self.gen_expr(mod, locals_map, arg)
            if is_sl:
                self.emit("    push rdx")
                self.emit("    push rax")
                extra_stack_words += 2
            else:
                self.emit("    push rax")
                extra_stack_words += 1

        pushed_regs: List[str] = []
        reg_idx = 0
        for arg, is_sl, rlv in reg_args:
            if rlv is not None:
                if rlv.is_self_ptr:
                    self.emit(f"    mov rax, [rbp - {rlv.offset}]")
                else:
                    self.emit(f"    lea rax, [rbp - {rlv.offset}]")
                self.emit("    push rax")
                pushed_regs.append(self.ARG_REGS[reg_idx])
                reg_idx += 1
            else:
                assert arg is not None
                self.gen_expr(mod, locals_map, arg)
                if is_sl:
                    self.emit("    push rax")
                    pushed_regs.append(self.ARG_REGS[reg_idx])
                    self.emit("    push rdx")
                    pushed_regs.append(self.ARG_REGS[reg_idx + 1])
                    reg_idx += 2
                else:
                    self.emit("    push rax")
                    pushed_regs.append(self.ARG_REGS[reg_idx])
                    reg_idx += 1

        for r in reversed(pushed_regs):
            self.emit(f"    pop {r}")
        if sret_saved_on_stack:
            self.emit("    mov r10, [rsp]")
        self.emit(f"    call {fsym}")
        if extra_stack_words > 0:
            self.emit(f"    add rsp, {extra_stack_words * 8}")

    def gen_expr(self, mod: ResolvedModule, locals_map: Dict[str, LocalVar], expr: Expr) -> None:
        if isinstance(expr, IntLit):
            self.emit(f"    mov rax, {expr.value}")
            return
        if isinstance(expr, BoolLit):
            self.emit(f"    mov rax, {1 if expr.value else 0}")
            return
        if isinstance(expr, StrLit):
            lbl = self.add_string(expr.raw_bytes)
            self.emit(f"    lea rax, [rip + {lbl}]")
            self.emit(f"    mov rdx, {len(expr.raw_bytes)}")
            return
        if isinstance(expr, IdentExpr):
            if expr.name in locals_map:
                lv = locals_map[expr.name]
                if lv.type_ref.is_slice():
                    self.emit(f"    mov rax, [rbp - {lv.offset}]")
                    self.emit(f"    mov rdx, [rbp - {lv.offset - 8}]")
                else:
                    self.emit(f"    mov rax, [rbp - {lv.offset}]")
                return
            if expr.name in mod.consts:
                self.emit(f"    mov rax, {mod.consts[expr.name][0]}")
                return
            if expr.name in mod.imported_consts:
                self.emit(f"    mov rax, {mod.imported_consts[expr.name]}")
                return
            raise NameError(f"{mod.abs_path}: Undefined identifier '{expr.name}'")
        if isinstance(expr, FieldExpr):
            if isinstance(expr.target, IdentExpr) and expr.target.name in mod.namespaces:
                dep = mod.namespaces[expr.target.name]
                val, is_exp = dep.consts[expr.field_name]
                if not is_exp:
                    raise PermissionError(f"Constant '{expr.field_name}' is private")
                self.emit(f"    mov rax, {val}")
                return
            if isinstance(expr.target, IdentExpr) and expr.target.name in locals_map:
                lv = locals_map[expr.target.name]
                tres = self.resolve_type_ref(mod, lv.type_ref)
                if tres is not None:
                    tdecl, owner_mod = tres
                    foff, fdecl = self.field_layout(owner_mod, tdecl, expr.field_name)
                    if lv.is_self_ptr:
                        self.emit(f"    mov r11, [rbp - {lv.offset}]")
                    else:
                        self.emit(f"    lea r11, [rbp - {lv.offset}]")
                    if fdecl.type_ref.is_slice():
                        self.emit(f"    mov rax, [r11 + {foff}]")
                        self.emit(f"    mov rdx, [r11 + {foff + 8}]")
                    else:
                        self.emit(f"    mov rax, [r11 + {foff}]")
                    return
            if expr.field_name in ("ptr", "len"):
                self.gen_expr(mod, locals_map, expr.target)
                if expr.field_name == "len":
                    self.emit("    mov rax, rdx")
                return
        if isinstance(expr, CastExpr):
            self.gen_expr(mod, locals_map, expr.expr)
            return
        if isinstance(expr, UnaryExpr):
            self.gen_expr(mod, locals_map, expr.operand)
            if expr.op == "-":
                self.emit("    neg rax")
            elif expr.op == "!":
                self.emit("    test rax, rax")
                self.emit("    sete al")
                self.emit("    movzx rax, al")
            return
        if isinstance(expr, BinaryExpr):
            self.gen_expr(mod, locals_map, expr.left)
            self.emit("    push rax")
            self.gen_expr(mod, locals_map, expr.right)
            self.emit("    mov rcx, rax")
            self.emit("    pop rax")
            if expr.op == "+":
                self.emit("    add rax, rcx")
            elif expr.op == "-":
                self.emit("    sub rax, rcx")
            elif expr.op == "*":
                self.emit("    imul rax, rcx")
            elif expr.op == "/":
                self.emit("    cqo")
                self.emit("    idiv rcx")
            elif expr.op == "%":
                self.emit("    cqo")
                self.emit("    idiv rcx")
                self.emit("    mov rax, rdx")
            elif expr.op == "&":
                self.emit("    and rax, rcx")
            elif expr.op == "|":
                self.emit("    or rax, rcx")
            elif expr.op == "&&":
                self.emit("    test rax, rax")
                self.emit("    setne al")
                self.emit("    movzx rax, al")
                self.emit("    test rcx, rcx")
                self.emit("    setne cl")
                self.emit("    movzx rcx, cl")
                self.emit("    and rax, rcx")
            elif expr.op == "||":
                self.emit("    or rax, rcx")
                self.emit("    test rax, rax")
                self.emit("    setne al")
                self.emit("    movzx rax, al")
            elif expr.op in ("==", "!=", "<", "<=", ">", ">="):
                cond_map = {"==": "sete", "!=": "setne", "<": "setl", "<=": "setle", ">": "setg", ">=": "setge"}
                self.emit("    cmp rax, rcx")
                self.emit(f"    {cond_map[expr.op]} al")
                self.emit("    movzx rax, al")
            return
        if isinstance(expr, CallExpr):
            self.gen_call_expr(mod, locals_map, expr, sret_saved_on_stack=False)
            return


class LLVMIRCodegen(BaseCodegen):
    """Generates pure-text LLVM IR (.ll) with `nobuiltin` to preserve Mirelia's zero-builtin guarantee."""

    def __init__(self, modules: List[ResolvedModule], target: str):
        super().__init__(modules)
        self.target = target
        self.tmp_counter = 0
        self.block_terminated = False

    def new_tmp(self, prefix: str = "t") -> str:
        self.tmp_counter += 1
        return f"%{prefix}{self.tmp_counter}"

    def llvm_sym(self, asm_sym: str, is_exact_link: bool = False) -> str:
        # On Darwin Mach-O, LLVM automatically prepends '_' unless prefixed with \01
        if self.target == "aarch64-macos":
            if asm_sym.startswith("_"):
                if is_exact_link:
                    return f'@"{chr(1)}{asm_sym}"'
                return f"@{asm_sym[1:]}"
            return f"@{asm_sym}"
        return f"@{asm_sym}"

    def llvm_fn_sym(self, fn: FuncDecl, asm_sym: str) -> str:
        if self.target == "aarch64-macos" and fn.link_name and fn.link_name.startswith("_"):
            return f'@"{chr(1)}{fn.link_name}"'
        return self.llvm_sym(asm_sym, is_exact_link=False)

    def escape_llvm_bytes(self, raw: bytes) -> str:
        out = []
        for b in raw:
            if 32 <= b <= 126 and b not in (34, 92):
                out.append(chr(b))
            else:
                out.append(f"\\{b:02X}")
        return "".join(out)

    def escape_llvm_str(self, text: str) -> str:
        return self.escape_llvm_bytes(text.encode("utf-8"))

    def llvm_ret_type(self, mod: ResolvedModule, tref: TypeRef) -> str:
        if tref.name in ("void", "never") or self.is_aggregate_type(mod, tref):
            return "void"
        if tref.is_slice():
            return "{ i64, i64 }"
        return "i64"

    def emit_copy_bytes(self, dst_ptr: str, src_ptr: str, size: int) -> None:
        # Copy word-by-word to avoid emitting llvm.memcpy intrinsics
        for off in range(0, size, 8):
            sp = src_ptr if off == 0 else self.new_tmp("sp")
            dp = dst_ptr if off == 0 else self.new_tmp("dp")
            if off != 0:
                self.emit(f"  {sp} = getelementptr i8, ptr {src_ptr}, i64 {off}")
                self.emit(f"  {dp} = getelementptr i8, ptr {dst_ptr}, i64 {off}")
            val = self.new_tmp("cv")
            self.emit(f"  {val} = load i64, ptr {sp}, align 8")
            self.emit(f"  store i64 {val}, ptr {dp}, align 8")

    def generate(self) -> str:
        triple = "arm64-apple-darwin" if self.target == "aarch64-macos" else "x86_64-unknown-linux-gnu"
        self.emit(f'; Generated by mireliac (backend: llvm, target: {self.target})')
        self.emit('; Zero-builtin Mirelia LLVM IR (all functions marked nobuiltin)')
        self.emit(f'target triple = "{triple}"')
        self.emit()

        # 1. Declare extern functions
        for mod in self.modules:
            for fn in mod.ast.funcs:
                if not fn.is_extern:
                    continue
                _, sym = mod.funcs[fn.name]
                lsym = self.llvm_fn_sym(fn, sym)
                rty = self.llvm_ret_type(mod, fn.ret_type)
                ptys = ["{ i64, i64 }" if p.type_ref.is_slice() else "i64" for p in fn.params]
                self.emit(f"declare {rty} {lsym}({', '.join(ptys)}) #0")
        self.emit()

        # 2. Emit global variables
        for mod in self.modules:
            for gname, (init_val, is_exp, gsym) in mod.globals.items():
                linkage = "" if is_exp else "internal "
                lsym = self.llvm_sym(gsym)
                self.emit(f"{lsym} = {linkage}global i64 {init_val}, align 8")
        self.emit()

        # 3. Emit functions and methods
        func_lines_start = len(self.lines)
        for mod in self.modules:
            self.emit(f"; === Module: {mod.mod_id} ===")
            for tdecl in mod.ast.types:
                for m in tdecl.methods:
                    _, sym = mod.method_syms[(tdecl.name, m.name)]
                    self.gen_func(mod, m, sym)
            for fn in mod.ast.funcs:
                if fn.is_extern:
                    continue
                _, sym = mod.funcs[fn.name]
                self.gen_func(mod, fn, sym)

        # 4. Emit string constants
        if self.strings:
            self.emit("; === String Constants ===")
            for lbl, raw in self.strings:
                n = max(len(raw), 1)
                data = raw if raw else b"\x00"
                esc = self.escape_llvm_bytes(data)
                self.emit(f'@{lbl} = private unnamed_addr constant [{n} x i8] c"{esc}", align 1')
            self.emit()

        self.emit("attributes #0 = { nounwind nobuiltin }")
        self.emit("attributes #1 = { naked noinline nounwind nobuiltin }")
        return "\n".join(self.lines) + "\n"

    def gen_func(self, mod: ResolvedModule, fn: FuncDecl, sym: str) -> None:
        lsym = self.llvm_fn_sym(fn, sym)
        linkage = "" if (fn.exported or fn.link_name) else "internal "

        if fn.naked:
            self.emit(f"define {linkage}void {lsym}() #1 {{")
            self.emit("entry:")
            all_ins: List[str] = []
            for stmt in fn.body:
                assert isinstance(stmt, AsmStmt)
                all_ins.extend(stmt.instructions)
            joined = self.escape_llvm_str("\n".join(all_ins))
            self.emit(f'  call void asm sideeffect "{joined}", ""()')
            self.emit("  unreachable")
            self.emit("}")
            self.emit()
            return

        rty = self.llvm_ret_type(mod, fn.ret_type)
        has_sret = self.is_aggregate_type(mod, fn.ret_type)
        params_ir: List[str] = []
        if has_sret:
            params_ir.append("ptr %__sret")
        if fn.has_self:
            params_ir.append("ptr %__arg_self")
        for idx, p in enumerate(fn.params):
            if p.type_ref.is_slice():
                params_ir.append(f"{{ i64, i64 }} %__arg_{idx}")
            elif self.is_aggregate_type(mod, p.type_ref):
                params_ir.append(f"ptr %__arg_{idx}")
            else:
                params_ir.append(f"i64 %__arg_{idx}")

        self.emit(f"define {linkage}{rty} {lsym}({', '.join(params_ir)}) #0 {{")
        self.emit("entry:")
        self.block_terminated = False

        # Allocate all local variables in entry block (for clean LLVM mem2reg)
        locals_map, _, _ = self.collect_locals(mod, fn)
        var_ptrs: Dict[str, str] = {}
        for vname, lv in locals_map.items():
            vp = f"%var_{vname}"
            var_ptrs[vname] = vp
            if lv.is_self_ptr:
                self.emit(f"  {vp} = alloca ptr, align 8")
            elif self.is_aggregate_type(mod, lv.type_ref):
                self.emit(f"  {vp} = alloca [{lv.size} x i8], align 8")
            elif lv.type_ref.is_slice():
                self.emit(f"  {vp} = alloca {{ i64, i64 }}, align 8")
            else:
                self.emit(f"  {vp} = alloca i64, align 8")

        if fn.has_self:
            self.emit(f"  store ptr %__arg_self, ptr {var_ptrs['self']}, align 8")

        for idx, p in enumerate(fn.params):
            vp = var_ptrs[p.name]
            if p.type_ref.is_slice():
                self.emit(f"  store {{ i64, i64 }} %__arg_{idx}, ptr {vp}, align 8")
            elif self.is_aggregate_type(mod, p.type_ref):
                sz = self.type_byte_size(mod, p.type_ref)
                self.emit_copy_bytes(vp, f"%__arg_{idx}", sz)
            else:
                self.emit(f"  store i64 %__arg_{idx}, ptr {vp}, align 8")

        for stmt in fn.body:
            if self.block_terminated:
                break
            self.gen_stmt(mod, locals_map, var_ptrs, stmt, fn, has_sret)

        if not self.block_terminated:
            if rty == "void":
                self.emit("  ret void")
            elif rty == "{ i64, i64 }":
                self.emit("  ret { i64, i64 } zeroinitializer")
            else:
                self.emit("  ret i64 0")

        self.emit("}")
        self.emit()

    def gen_agg_into(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        var_ptrs: Dict[str, str],
        expr: Expr,
        dst_ptr: str,
    ) -> None:
        if isinstance(expr, StructInitExpr):
            tres = self.resolve_type_name(mod, expr.type_name, expr.namespace)
            assert tres is not None
            tdecl, owner_mod = tres
            for fname, fexpr in expr.field_inits:
                foff, fdecl = self.field_layout(owner_mod, tdecl, fname)
                val, is_sl = self.gen_expr(mod, locals_map, var_ptrs, fexpr)
                fp = dst_ptr if foff == 0 else self.new_tmp("fp")
                if foff != 0:
                    self.emit(f"  {fp} = getelementptr i8, ptr {dst_ptr}, i64 {foff}")
                if is_sl:
                    self.emit(f"  store {{ i64, i64 }} {val}, ptr {fp}, align 8")
                else:
                    self.emit(f"  store i64 {val}, ptr {fp}, align 8")
            return

        if isinstance(expr, CallExpr):
            self.gen_call(mod, locals_map, var_ptrs, expr, sret_ptr=dst_ptr)
            return

        if isinstance(expr, IdentExpr) and expr.name in locals_map:
            lv = locals_map[expr.name]
            if lv.is_self_ptr:
                sp = self.new_tmp("selfp")
                self.emit(f"  {sp} = load ptr, ptr {var_ptrs[expr.name]}, align 8")
            else:
                sp = var_ptrs[expr.name]
            sz = self.type_byte_size(mod, lv.type_ref)
            self.emit_copy_bytes(dst_ptr, sp, sz)
            return

        raise NotImplementedError(f"{mod.abs_path}: Unsupported aggregate expr in LLVM backend: {expr}")

    def gen_stmt(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        var_ptrs: Dict[str, str],
        stmt: Stmt,
        fn: FuncDecl,
        has_sret: bool,
    ) -> None:
        if isinstance(stmt, VarDeclStmt):
            lv = locals_map[stmt.name]
            vp = var_ptrs[stmt.name]
            if self.is_aggregate_type(mod, lv.type_ref):
                self.gen_agg_into(mod, locals_map, var_ptrs, stmt.init, vp)
            else:
                val, is_sl = self.gen_expr(mod, locals_map, var_ptrs, stmt.init)
                if is_sl:
                    self.emit(f"  store {{ i64, i64 }} {val}, ptr {vp}, align 8")
                else:
                    self.emit(f"  store i64 {val}, ptr {vp}, align 8")
            return

        if isinstance(stmt, AssignStmt):
            if stmt.name in locals_map:
                lv = locals_map[stmt.name]
                vp = var_ptrs[stmt.name]
                if self.is_aggregate_type(mod, lv.type_ref):
                    self.gen_agg_into(mod, locals_map, var_ptrs, stmt.value, vp)
                else:
                    val, is_sl = self.gen_expr(mod, locals_map, var_ptrs, stmt.value)
                    if is_sl:
                        self.emit(f"  store {{ i64, i64 }} {val}, ptr {vp}, align 8")
                    else:
                        self.emit(f"  store i64 {val}, ptr {vp}, align 8")
                return
            gsym = None
            if stmt.name in mod.globals:
                gsym = mod.globals[stmt.name][2]
            elif stmt.name in mod.imported_globals:
                gsym = mod.imported_globals[stmt.name]
            if gsym is not None:
                val, _ = self.gen_expr(mod, locals_map, var_ptrs, stmt.value)
                self.emit(f"  store i64 {val}, ptr {self.llvm_sym(gsym)}, align 8")
                return
            raise NameError(f"{mod.abs_path}:{stmt.line}: Unknown variable '{stmt.name}'")

        if isinstance(stmt, FieldAssignStmt):
            lv = locals_map[stmt.target_name]
            tres = self.resolve_type_ref(mod, lv.type_ref)
            assert tres is not None
            tdecl, owner_mod = tres
            foff, fdecl = self.field_layout(owner_mod, tdecl, stmt.field_name)
            val, is_sl = self.gen_expr(mod, locals_map, var_ptrs, stmt.value)
            if lv.is_self_ptr:
                base_ptr = self.new_tmp("selfp")
                self.emit(f"  {base_ptr} = load ptr, ptr {var_ptrs[stmt.target_name]}, align 8")
            else:
                base_ptr = var_ptrs[stmt.target_name]
            fp = base_ptr if foff == 0 else self.new_tmp("fp")
            if foff != 0:
                self.emit(f"  {fp} = getelementptr i8, ptr {base_ptr}, i64 {foff}")
            if is_sl:
                self.emit(f"  store {{ i64, i64 }} {val}, ptr {fp}, align 8")
            else:
                self.emit(f"  store i64 {val}, ptr {fp}, align 8")
            return

        if isinstance(stmt, ReturnStmt):
            if stmt.value is not None:
                if has_sret:
                    self.gen_agg_into(mod, locals_map, var_ptrs, stmt.value, "%__sret")
                    self.emit("  ret void")
                else:
                    val, is_sl = self.gen_expr(mod, locals_map, var_ptrs, stmt.value)
                    if is_sl:
                        self.emit(f"  ret {{ i64, i64 }} {val}")
                    else:
                        self.emit(f"  ret i64 {val}")
            else:
                self.emit("  ret void")
            self.block_terminated = True
            return

        if isinstance(stmt, IfStmt):
            then_lbl = self.new_label("then")
            else_lbl = self.new_label("else")
            end_lbl = self.new_label("endif")
            cond_val, _ = self.gen_expr(mod, locals_map, var_ptrs, stmt.cond)
            c1 = self.new_tmp("cond")
            self.emit(f"  {c1} = icmp ne i64 {cond_val}, 0")
            self.emit(f"  br i1 {c1}, label %{then_lbl}, label %{else_lbl if stmt.else_body else end_lbl}")

            self.emit(f"{then_lbl}:")
            self.block_terminated = False
            for s in stmt.then_body:
                if self.block_terminated:
                    break
                self.gen_stmt(mod, locals_map, var_ptrs, s, fn, has_sret)
            if not self.block_terminated:
                self.emit(f"  br label %{end_lbl}")

            if stmt.else_body:
                self.emit(f"{else_lbl}:")
                self.block_terminated = False
                for s in stmt.else_body:
                    if self.block_terminated:
                        break
                    self.gen_stmt(mod, locals_map, var_ptrs, s, fn, has_sret)
                if not self.block_terminated:
                    self.emit(f"  br label %{end_lbl}")

            self.emit(f"{end_lbl}:")
            self.block_terminated = False
            return

        if isinstance(stmt, WhileStmt):
            cond_lbl = self.new_label("wcond")
            body_lbl = self.new_label("wbody")
            end_lbl = self.new_label("wend")
            self.loop_stack.append((cond_lbl, end_lbl))
            self.emit(f"  br label %{cond_lbl}")
            self.emit(f"{cond_lbl}:")
            self.block_terminated = False
            cond_val, _ = self.gen_expr(mod, locals_map, var_ptrs, stmt.cond)
            c1 = self.new_tmp("wcmp")
            self.emit(f"  {c1} = icmp ne i64 {cond_val}, 0")
            self.emit(f"  br i1 {c1}, label %{body_lbl}, label %{end_lbl}")

            self.emit(f"{body_lbl}:")
            self.block_terminated = False
            for s in stmt.body:
                if self.block_terminated:
                    break
                self.gen_stmt(mod, locals_map, var_ptrs, s, fn, has_sret)
            if not self.block_terminated:
                self.emit(f"  br label %{cond_lbl}")

            self.emit(f"{end_lbl}:")
            self.block_terminated = False
            self.loop_stack.pop()
            return

        if isinstance(stmt, BreakStmt):
            self.emit(f"  br label %{self.loop_stack[-1][1]}")
            self.block_terminated = True
            return

        if isinstance(stmt, ContinueStmt):
            self.emit(f"  br label %{self.loop_stack[-1][0]}")
            self.block_terminated = True
            return

        if isinstance(stmt, ExprStmt):
            if isinstance(stmt.expr, CallExpr):
                fdecl, _, _ = self.resolve_call(mod, locals_map, stmt.expr.callee)
                if self.is_aggregate_type(mod, fdecl.ret_type):
                    sz = self.type_byte_size(mod, fdecl.ret_type)
                    tmp_sret = self.new_tmp("discard_sret")
                    self.emit(f"  {tmp_sret} = alloca [{sz} x i8], align 8")
                    self.gen_call(mod, locals_map, var_ptrs, stmt.expr, sret_ptr=tmp_sret)
                    return
            self.gen_expr(mod, locals_map, var_ptrs, stmt.expr)
            return

        if isinstance(stmt, AsmStmt):
            self.gen_asm_stmt(mod, locals_map, var_ptrs, stmt)
            return

    def gen_asm_stmt(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        var_ptrs: Dict[str, str],
        stmt: AsmStmt,
    ) -> None:
        constraints: List[str] = []
        in_vals: List[str] = []

        for out_op in stmt.outputs:
            constraints.append(f"={{{out_op.reg}}}")

        for out_op in stmt.outputs:
            if out_op.mode == "inout":
                v = self.new_tmp("asio")
                self.emit(f"  {v} = load i64, ptr {var_ptrs[out_op.var_name]}, align 8")
                constraints.append(f"{{{out_op.reg}}}")
                in_vals.append(f"i64 {v}")

        for in_op in stmt.inputs:
            v, _ = self.gen_expr(mod, locals_map, var_ptrs, in_op.expr)
            constraints.append(f"{{{in_op.reg}}}")
            in_vals.append(f"i64 {v}")

        for cl in stmt.clobbers:
            constraints.append(f"~{{{cl}}}")

        tpl = self.escape_llvm_str("\n".join(stmt.instructions))
        cstr = ",".join(constraints)
        se = "sideeffect " if (stmt.volatile or len(stmt.outputs) == 0) else ""
        args_ir = ", ".join(in_vals)

        if len(stmt.outputs) == 0:
            self.emit(f'  call void asm {se}"{tpl}", "{cstr}"({args_ir})')
        elif len(stmt.outputs) == 1:
            res = self.new_tmp("asmr")
            self.emit(f'  {res} = call i64 asm {se}"{tpl}", "{cstr}"({args_ir})')
            self.emit(f"  store i64 {res}, ptr {var_ptrs[stmt.outputs[0].var_name]}, align 8")
        else:
            rty = "{ " + ", ".join(["i64"] * len(stmt.outputs)) + " }"
            res = self.new_tmp("asmr")
            self.emit(f'  {res} = call {rty} asm {se}"{tpl}", "{cstr}"({args_ir})')
            for idx, out_op in enumerate(stmt.outputs):
                ev = self.new_tmp("asme")
                self.emit(f"  {ev} = extractvalue {rty} {res}, {idx}")
                self.emit(f"  store i64 {ev}, ptr {var_ptrs[out_op.var_name]}, align 8")

    def gen_call(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        var_ptrs: Dict[str, str],
        expr: CallExpr,
        sret_ptr: Optional[str] = None,
    ) -> Tuple[str, bool]:
        fdecl, fsym, recv_lv = self.resolve_call(mod, locals_map, expr.callee)
        lsym = self.llvm_fn_sym(fdecl, fsym)
        args_ir: List[str] = []

        if sret_ptr is not None:
            args_ir.append(f"ptr {sret_ptr}")

        if recv_lv is not None:
            if recv_lv.is_self_ptr:
                rp = self.new_tmp("recvp")
                self.emit(f"  {rp} = load ptr, ptr {var_ptrs[recv_lv.name]}, align 8")
                args_ir.append(f"ptr {rp}")
            else:
                args_ir.append(f"ptr {var_ptrs[recv_lv.name]}")

        for arg, param in zip(expr.args, fdecl.params):
            if param.type_ref.is_slice():
                v, _ = self.gen_expr(mod, locals_map, var_ptrs, arg)
                args_ir.append(f"{{ i64, i64 }} {v}")
            elif self.is_aggregate_type(mod, param.type_ref):
                assert isinstance(arg, IdentExpr) and arg.name in locals_map
                alv = locals_map[arg.name]
                if alv.is_self_ptr:
                    ap = self.new_tmp("argp")
                    self.emit(f"  {ap} = load ptr, ptr {var_ptrs[arg.name]}, align 8")
                    args_ir.append(f"ptr {ap}")
                else:
                    args_ir.append(f"ptr {var_ptrs[arg.name]}")
            else:
                v, _ = self.gen_expr(mod, locals_map, var_ptrs, arg)
                args_ir.append(f"i64 {v}")

        rty = self.llvm_ret_type(mod, fdecl.ret_type)
        if rty == "void":
            self.emit(f"  call void {lsym}({', '.join(args_ir)})")
            return "0", False
        res = self.new_tmp("call")
        self.emit(f"  {res} = call {rty} {lsym}({', '.join(args_ir)})")
        return res, fdecl.ret_type.is_slice()

    def gen_expr(
        self,
        mod: ResolvedModule,
        locals_map: Dict[str, LocalVar],
        var_ptrs: Dict[str, str],
        expr: Expr,
    ) -> Tuple[str, bool]:
        if isinstance(expr, IntLit):
            return str(expr.value), False
        if isinstance(expr, BoolLit):
            return ("1" if expr.value else "0"), False
        if isinstance(expr, StrLit):
            lbl = self.add_string(expr.raw_bytes)
            p = self.new_tmp("sp")
            self.emit(f"  {p} = ptrtoint ptr @{lbl} to i64")
            s1 = self.new_tmp("sl")
            s2 = self.new_tmp("sl")
            self.emit(f"  {s1} = insertvalue {{ i64, i64 }} undef, i64 {p}, 0")
            self.emit(f"  {s2} = insertvalue {{ i64, i64 }} {s1}, i64 {len(expr.raw_bytes)}, 1")
            return s2, True
        if isinstance(expr, IdentExpr):
            if expr.name in locals_map:
                lv = locals_map[expr.name]
                vp = var_ptrs[expr.name]
                v = self.new_tmp("lv")
                if lv.type_ref.is_slice():
                    self.emit(f"  {v} = load {{ i64, i64 }}, ptr {vp}, align 8")
                    return v, True
                self.emit(f"  {v} = load i64, ptr {vp}, align 8")
                return v, False
            if expr.name in mod.consts:
                return str(mod.consts[expr.name][0]), False
            if expr.name in mod.imported_consts:
                return str(mod.imported_consts[expr.name]), False
            if expr.name in mod.globals:
                v = self.new_tmp("gv")
                self.emit(f"  {v} = load i64, ptr {self.llvm_sym(mod.globals[expr.name][2])}, align 8")
                return v, False
            if expr.name in mod.imported_globals:
                v = self.new_tmp("gv")
                self.emit(f"  {v} = load i64, ptr {self.llvm_sym(mod.imported_globals[expr.name])}, align 8")
                return v, False
            raise NameError(f"{mod.abs_path}: Undefined identifier '{expr.name}'")
        if isinstance(expr, FieldExpr):
            if isinstance(expr.target, IdentExpr) and expr.target.name in mod.namespaces:
                dep = mod.namespaces[expr.target.name]
                val, is_exp = dep.consts[expr.field_name]
                if not is_exp:
                    raise PermissionError(f"Constant '{expr.field_name}' is private")
                return str(val), False
            if isinstance(expr.target, IdentExpr) and expr.field_name == "size":
                tres = self.resolve_type_name(mod, expr.target.name)
                if tres is not None:
                    return str(self.type_byte_size(mod, TypeRef(expr.target.name))), False
            if isinstance(expr.target, IdentExpr) and expr.target.name in locals_map:
                lv = locals_map[expr.target.name]
                tres = self.resolve_type_ref(mod, lv.type_ref)
                if tres is not None:
                    tdecl, owner_mod = tres
                    foff, fdecl = self.field_layout(owner_mod, tdecl, expr.field_name)
                    if lv.is_self_ptr:
                        bp = self.new_tmp("selfp")
                        self.emit(f"  {bp} = load ptr, ptr {var_ptrs[expr.target.name]}, align 8")
                    else:
                        bp = var_ptrs[expr.target.name]
                    fp = bp if foff == 0 else self.new_tmp("fp")
                    if foff != 0:
                        self.emit(f"  {fp} = getelementptr i8, ptr {bp}, i64 {foff}")
                    fv = self.new_tmp("fv")
                    if fdecl.type_ref.is_slice():
                        self.emit(f"  {fv} = load {{ i64, i64 }}, ptr {fp}, align 8")
                        return fv, True
                    self.emit(f"  {fv} = load i64, ptr {fp}, align 8")
                    return fv, False
            if expr.field_name in ("ptr", "len"):
                sv, _ = self.gen_expr(mod, locals_map, var_ptrs, expr.target)
                ev = self.new_tmp("sf")
                idx = 0 if expr.field_name == "ptr" else 1
                self.emit(f"  {ev} = extractvalue {{ i64, i64 }} {sv}, {idx}")
                return ev, False
            raise SyntaxError(f"{mod.abs_path}: Unsupported field access '.{expr.field_name}'")
        if isinstance(expr, CastExpr):
            return self.gen_expr(mod, locals_map, var_ptrs, expr.expr)
        if isinstance(expr, UnaryExpr):
            v, _ = self.gen_expr(mod, locals_map, var_ptrs, expr.operand)
            r = self.new_tmp("un")
            if expr.op == "-":
                self.emit(f"  {r} = sub i64 0, {v}")
            elif expr.op == "!":
                c = self.new_tmp("notc")
                self.emit(f"  {c} = icmp eq i64 {v}, 0")
                self.emit(f"  {r} = zext i1 {c} to i64")
            return r, False
        if isinstance(expr, BinaryExpr):
            lv, _ = self.gen_expr(mod, locals_map, var_ptrs, expr.left)
            rv, _ = self.gen_expr(mod, locals_map, var_ptrs, expr.right)
            r = self.new_tmp("bin")
            if expr.op == "+":
                self.emit(f"  {r} = add i64 {lv}, {rv}")
            elif expr.op == "-":
                self.emit(f"  {r} = sub i64 {lv}, {rv}")
            elif expr.op == "*":
                self.emit(f"  {r} = mul i64 {lv}, {rv}")
            elif expr.op == "/":
                self.emit(f"  {r} = sdiv i64 {lv}, {rv}")
            elif expr.op == "%":
                self.emit(f"  {r} = srem i64 {lv}, {rv}")
            elif expr.op == "&":
                self.emit(f"  {r} = and i64 {lv}, {rv}")
            elif expr.op == "|":
                self.emit(f"  {r} = or i64 {lv}, {rv}")
            elif expr.op == "^":
                self.emit(f"  {r} = xor i64 {lv}, {rv}")
            elif expr.op == "<<":
                self.emit(f"  {r} = shl i64 {lv}, {rv}")
            elif expr.op == ">>":
                self.emit(f"  {r} = ashr i64 {lv}, {rv}")
            elif expr.op == "&&":
                c1 = self.new_tmp("lc")
                c2 = self.new_tmp("rc")
                c3 = self.new_tmp("ac")
                self.emit(f"  {c1} = icmp ne i64 {lv}, 0")
                self.emit(f"  {c2} = icmp ne i64 {rv}, 0")
                self.emit(f"  {c3} = and i1 {c1}, {c2}")
                self.emit(f"  {r} = zext i1 {c3} to i64")
            elif expr.op == "||":
                o1 = self.new_tmp("orv")
                c1 = self.new_tmp("orc")
                self.emit(f"  {o1} = or i64 {lv}, {rv}")
                self.emit(f"  {c1} = icmp ne i64 {o1}, 0")
                self.emit(f"  {r} = zext i1 {c1} to i64")
            elif expr.op in ("==", "!=", "<", "<=", ">", ">="):
                pred = {"==": "eq", "!=": "ne", "<": "slt", "<=": "sle", ">": "sgt", ">=": "sge"}[expr.op]
                c = self.new_tmp("cmp")
                self.emit(f"  {c} = icmp {pred} i64 {lv}, {rv}")
                self.emit(f"  {r} = zext i1 {c} to i64")
            return r, False
        if isinstance(expr, CallExpr):
            return self.gen_call(mod, locals_map, var_ptrs, expr, sret_ptr=None)
        raise NotImplementedError(f"Unsupported expr in LLVM backend: {expr}")


# =============================================================================
# 6. CLI Entry
# =============================================================================

def main() -> int:
    ap = argparse.ArgumentParser(description="Mirelia Prototype Compiler (zero-builtin, asm-rooted)")
    ap.add_argument("input", help="Entry .mirs source file")
    ap.add_argument("-o", "--output", required=True, help="Output assembly (.s) file")
    ap.add_argument(
        "--target",
        choices=["aarch64-macos", "x86_64-linux"],
        default="aarch64-macos",
        help="Target architecture/OS (default: aarch64-macos)",
    )
    ap.add_argument(
        "--backend",
        choices=["asm", "llvm"],
        default="asm",
        help="Codegen backend: native assembly ('asm') or LLVM IR ('llvm')",
    )
    ap.add_argument(
        "--opt",
        choices=["O0", "O1", "O2", "O3"],
        default="O2",
        help="Optimization level when building via LLVM backend (default: O2)",
    )
    ap.add_argument("--std-dir", default=None, help="Path to Mirelia std directory")
    ap.add_argument("--build", default=None, help="Also assemble & link executable (aarch64-macos)")
    ap.add_argument("--link", action="append", default=[], help="Extra object files or linker flags (e.g. foo.o)")
    ap.add_argument("-L", dest="lib_dirs", action="append", default=[], help="Library search directory")
    ap.add_argument("-l", dest="libs", action="append", default=[], help="External library to link (e.g. -lm)")
    args = ap.parse_args()

    compiler_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(compiler_dir)
    std_dir = args.std_dir or os.path.join(project_root, "std")

    loader = ModuleLoader(std_root=std_dir, project_root=project_root, target=args.target)
    loader.load(args.input)

    if args.backend == "llvm":
        codegen = LLVMIRCodegen(loader.order, target=args.target)
    elif args.target == "aarch64-macos":
        codegen = AArch64MacOSCodegen(loader.order)
    else:
        codegen = X86_64LinuxCodegen(loader.order)

    out_text = codegen.generate()
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(out_text)

    print(f"[mireliac] Compiled {len(loader.order)} module(s) -> {args.output} ({args.backend}/{args.target})")

    if args.build:
        if args.target != "aarch64-macos":
            print("[mireliac] --build is only configured for local aarch64-macos host", file=sys.stderr)
            return 1
        cmd = ["clang", "-nostdlib", "-e", "_start", "-lSystem"]
        if args.backend == "llvm":
            cmd.extend([f"-{args.opt}", "-fno-builtin", "-Wno-override-module"])
        cmd.append(args.output)
        for d in args.lib_dirs:
            cmd.append(f"-L{d}")
        for extra in args.link:
            cmd.append(extra)
        for lib in args.libs:
            cmd.append(f"-l{lib}")
        cmd.extend(["-o", args.build])
        print(f"[mireliac] Linking native binary: {' '.join(cmd)}")
        subprocess.run(cmd, check=True)
        print(f"[mireliac] Built executable -> {args.build}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
