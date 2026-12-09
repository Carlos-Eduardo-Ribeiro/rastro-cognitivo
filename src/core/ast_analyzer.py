"""Extrator de AST e Filtro Determinístico de Mudanças Vitais (Passos 2 e 3).

Implementa integralmente como REGRA determinística (sem custo de LLM):
- Parsing AST nativo para Python (módulo `ast`).
- Parsing estrutural leve para JavaScript/TypeScript/Java/C#/C++.
- Comparação estrutural (AST Diff) ignorando comentários, formatação e configs.
- Detecção de mudanças arquiteturais vitais (classes, assinaturas, padrões como
  Singleton/Factory/Observer, complexidade ciclomática, tratamento de erros,
  recursão, inserções massivas estilo Ctrl+V).
- Extração de vocabulário técnico da AST para injeção no Whisper (`initial_prompt`).
"""

from __future__ import annotations

import ast
import difflib
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from src.config import DEFAULT_CONFIG, IGNORED_EXTENSIONS, SUPPORTED_CODE_EXTENSIONS


@dataclass
class SymbolInfo:
    """Representação estrutural de uma classe ou função extraída da AST."""

    kind: str  # "class" | "function" | "method"
    name: str
    parent: str | None = None
    bases: list[str] = field(default_factory=list)
    params: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    complexity: int = 1
    calls: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    has_try_except: bool = False
    is_recursive: bool = False
    is_async: bool = False
    line_count: int = 1


@dataclass
class CodeStructure:
    """Resumo estrutural extraído da árvore sintática de um arquivo."""

    language: str
    imports: list[str] = field(default_factory=list)
    symbols: dict[str, SymbolInfo] = field(default_factory=dict)
    top_level_vars: list[str] = field(default_factory=list)
    top_level_calls: list[str] = field(default_factory=list)
    data_keys: list[str] = field(default_factory=list)
    has_arithmetic_ops: bool = False
    total_complexity: int = 0
    detected_patterns: list[str] = field(default_factory=list)
    identifiers: list[str] = field(default_factory=list)
    parse_error: str | None = None


@dataclass
class StructuralChange:
    """Uma mudança estrutural detectada entre duas versões da AST."""

    change_type: str
    symbol: str
    detail: str
    severity: str  # "high" | "medium" | "low"


@dataclass
class ASTAnalysisResult:
    """Resultado completo dos Passos 2 e 3 do fluxograma Rastro Cognitivo."""

    file_path: str
    language: str
    is_vital_change: bool
    ignored_reason: str | None
    primary_category: str
    changes: list[StructuralChange]
    detected_patterns: list[str]
    complexity_before: int
    complexity_after: int
    complexity_delta: int
    added_code_lines: int
    ast_summary: str
    ast_vocabulary: list[str]
    reflective_question: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _detect_language(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    mapping = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".java": "java",
        ".cs": "csharp",
        ".cpp": "cpp",
        ".cc": "cpp",
        ".c": "c",
        ".go": "go",
        ".rs": "rust",
    }
    return mapping.get(ext, "unknown")


def _python_complexity(node: ast.AST) -> int:
    """Calcula complexidade ciclomática aproximada para um nó AST Python."""
    complexity = 1
    branch_nodes = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.With,
        ast.AsyncWith,
        ast.ExceptHandler,
        ast.IfExp,
        ast.comprehension,
        ast.Match,
    )
    for child in ast.walk(node):
        if isinstance(child, branch_nodes):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += max(0, len(child.values) - 1)
    return complexity


def _expr_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _expr_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Call):
        return _expr_name(node.func)
    return ""


def extract_python_structure(source: str) -> CodeStructure:
    """Extrai AST estrutural completa de código-fonte Python."""
    structure = CodeStructure(language="python")
    if not source.strip():
        return structure

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        structure.parse_error = f"SyntaxError na linha {exc.lineno}: {exc.msg}"
        return structure

    identifiers: set[str] = set()
    imports: set[str] = set()
    top_vars: set[str] = set()
    top_calls: set[str] = set()
    data_keys: set[str] = set()
    has_arith = False

    def _collect_expr_metadata(expr: ast.AST) -> None:
        nonlocal has_arith
        for sub in ast.walk(expr):
            if isinstance(sub, ast.Call):
                cname = _expr_name(sub.func)
                if cname:
                    top_calls.add(cname)
                    # Adiciona nome base e atributo final (ex: df.groupby -> groupby)
                    for part in cname.split("."):
                        if len(part) >= 2:
                            identifiers.add(part)
            elif isinstance(sub, ast.Subscript):
                sl = sub.slice
                if isinstance(sl, ast.Constant) and isinstance(sl.value, str) and len(sl.value) >= 2:
                    data_keys.add(sl.value)
                    identifiers.add(sl.value)
            elif isinstance(sub, ast.Dict):
                for k in sub.keys:
                    if isinstance(k, ast.Constant) and isinstance(k.value, str) and len(k.value) >= 2:
                        data_keys.add(k.value)
                        identifiers.add(k.value)
            elif isinstance(sub, ast.BinOp) and isinstance(
                sub.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
            ):
                has_arith = True

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
                identifiers.add(alias.name.split(".")[0])
                if alias.asname:
                    identifiers.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                full = f"{mod}.{alias.name}" if mod else alias.name
                imports.add(full)
                identifiers.add(alias.name)
        elif isinstance(node, ast.ClassDef):
            bases = [_expr_name(b) for b in node.bases if _expr_name(b)]
            decorators = [_expr_name(d) for d in node.decorator_list if _expr_name(d)]
            class_attrs: list[str] = []
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        name = _expr_name(target)
                        if name:
                            class_attrs.append(name)
                            identifiers.add(name)
                elif isinstance(item, ast.AnnAssign):
                    name = _expr_name(item.target)
                    if name:
                        class_attrs.append(name)
                        identifiers.add(name)

            line_count = max(1, (getattr(node, "end_lineno", node.lineno) - node.lineno + 1))
            cls_info = SymbolInfo(
                kind="class",
                name=node.name,
                bases=bases,
                decorators=decorators,
                complexity=_python_complexity(node),
                attributes=sorted(set(class_attrs)),
                line_count=line_count,
            )
            structure.symbols[f"class:{node.name}"] = cls_info
            identifiers.add(node.name)
            identifiers.update(bases)

            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    method_info = _extract_python_func(item, parent=node.name)
                    structure.symbols[f"method:{node.name}.{item.name}"] = method_info
                    identifiers.add(item.name)
                    identifiers.update(method_info.params)
                    identifiers.update(method_info.attributes)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_info = _extract_python_func(node, parent=None)
            structure.symbols[f"function:{node.name}"] = func_info
            identifiers.add(node.name)
            identifiers.update(func_info.params)
            identifiers.update(func_info.attributes)
        else:
            # Extrai estrutura de scripts top-level (ex.: pipelines Pandas/DataFrame/análise)
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        top_vars.add(target.id)
                        identifiers.add(target.id)
                    elif isinstance(target, ast.Subscript):
                        _collect_expr_metadata(target)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                top_vars.add(node.target.id)
                identifiers.add(node.target.id)
            _collect_expr_metadata(node)

    structure.imports = sorted(imports)
    structure.top_level_vars = sorted(top_vars)
    structure.top_level_calls = sorted(top_calls)
    structure.data_keys = sorted(data_keys)
    structure.has_arithmetic_ops = has_arith
    structure.total_complexity = sum(
        s.complexity for s in structure.symbols.values() if s.kind in {"function", "method"}
    )
    if structure.total_complexity == 0:
        structure.total_complexity = _python_complexity(tree) - 1

    structure.detected_patterns = _detect_architectural_patterns(structure, source)
    structure.identifiers = sorted(i for i in identifiers if len(i) >= 2 and not i.startswith("__"))
    return structure


def _extract_python_func(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    parent: str | None,
) -> SymbolInfo:
    params = [a.arg for a in node.args.args if a.arg not in {"self", "cls"}]
    decorators = [_expr_name(d) for d in node.decorator_list if _expr_name(d)]
    calls: set[str] = set()
    attrs: set[str] = set()
    has_try = False
    is_recursive = False

    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            cname = _expr_name(child.func)
            if cname:
                calls.add(cname)
                if cname == node.name or (
                    cname.startswith(("self.", "cls.")) and cname.endswith(f".{node.name}")
                ):
                    is_recursive = True
        elif isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name):
            if child.value.id in {"self", "cls"}:
                attrs.add(child.attr)
        elif isinstance(child, ast.Try):
            has_try = True

    line_count = max(1, (getattr(node, "end_lineno", node.lineno) - node.lineno + 1))
    return SymbolInfo(
        kind="method" if parent else "function",
        name=node.name,
        parent=parent,
        params=params,
        decorators=decorators,
        complexity=_python_complexity(node),
        calls=sorted(calls),
        attributes=sorted(attrs),
        has_try_except=has_try,
        is_recursive=is_recursive,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        line_count=line_count,
    )


def _strip_c_style_comments(source: str) -> str:
    no_block = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    no_line = re.sub(r"//.*", "", no_block)
    return no_line


def extract_c_family_structure(source: str, language: str) -> CodeStructure:
    """Extrator estrutural leve para Java, JavaScript, TypeScript, C#, C++."""
    structure = CodeStructure(language=language)
    cleaned = _strip_c_style_comments(source)
    if not cleaned.strip():
        return structure

    identifiers: set[str] = set()
    imports: set[str] = set()

    for m in re.finditer(r"^\s*(?:import|using|#include)\s+([^\n;]+)", cleaned, re.MULTILINE):
        imp = m.group(1).strip().strip('"<>')
        imports.add(imp)

    class_pattern = re.compile(
        r"\b(?:export\s+)?(?:abstract\s+|public\s+|private\s+)?(?:class|interface)\s+"
        r"([A-Za-z_]\w*)(?:\s+(?:extends|implements|:)\s+([A-Za-z0-9_,\s<>]+))?"
    )
    for m in class_pattern.finditer(cleaned):
        cls_name = m.group(1)
        bases_raw = m.group(2) or ""
        bases = [b.strip() for b in re.split(r"[,:]", bases_raw) if b.strip()]
        attrs = re.findall(
            r"\b(?:private|public|protected)?\s*static\s+(?:final\s+|readonly\s+)?(?:[A-Za-z_][\w<>]*\s+)?([A-Za-z_]\w*)",
            cleaned,
        )
        structure.symbols[f"class:{cls_name}"] = SymbolInfo(
            kind="class",
            name=cls_name,
            bases=bases,
            attributes=sorted(set(attrs)),
            complexity=1,
            line_count=max(1, len(cleaned.splitlines())),
        )
        identifiers.add(cls_name)
        identifiers.update(attrs)
        identifiers.update(bases)

    func_patterns = [
        re.compile(r"\b(?:async\s+)?function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)"),
        re.compile(
            r"\b(?:public|private|protected|static|async)\s+(?:static\s+)?(?:[A-Za-z_][\w<>\[\]]*\s+)?"
            r"([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{"
        ),
        re.compile(r"\b(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>"),
    ]
    keywords = {"if", "for", "while", "switch", "catch", "constructor", "return"}
    for pat in func_patterns:
        for m in pat.finditer(cleaned):
            fname = m.group(1)
            if fname in keywords:
                continue
            raw_params = m.group(2).strip()
            params = [
                p.strip().split()[-1].split(":")[0].split("=")[0].strip()
                for p in raw_params.split(",")
                if p.strip()
            ]
            key = f"function:{fname}"
            if key not in structure.symbols:
                structure.symbols[key] = SymbolInfo(
                    kind="function",
                    name=fname,
                    params=params,
                    complexity=1,
                    has_try_except="try" in cleaned and "catch" in cleaned,
                )
                identifiers.add(fname)
                identifiers.update(p for p in params if p)

    branch_tokens = re.findall(r"\b(?:if|else\s+if|for|while|case|catch|\?\s*|&&|\|\|)\b", cleaned)
    structure.total_complexity = len(branch_tokens)
    structure.imports = sorted(imports)
    structure.detected_patterns = _detect_architectural_patterns(structure, cleaned)
    structure.identifiers = sorted(i for i in identifiers if len(i) >= 2)
    return structure


def extract_structure(source: str, file_path: str) -> CodeStructure:
    """Extrai estrutura sintática conforme a linguagem do arquivo."""
    lang = _detect_language(file_path)
    if lang == "python":
        return extract_python_structure(source)
    if lang != "unknown":
        return extract_c_family_structure(source, lang)
    return CodeStructure(language="unknown")


def _detect_architectural_patterns(structure: CodeStructure, source: str) -> list[str]:
    """Identifica padrões arquiteturais e decisões estruturais relevantes."""
    patterns: list[str] = []
    lower_src = source.lower()
    all_attrs = {a.lower() for s in structure.symbols.values() for a in s.attributes}
    all_names = {s.name.lower() for s in structure.symbols.values()}

    # Singleton
    has_instance_attr = any("instance" in a or "instancia" in a for a in all_attrs) or bool(
        re.search(r"\b(?:private\s+static|static\s+private|_instance|__instance)\b", lower_src)
    )
    has_singleton_hook = (
        "__new__" in all_names
        or "getinstance" in all_names
        or "get_instance" in all_names
        or "singleton" in lower_src
    )
    if has_instance_attr or has_singleton_hook:
        patterns.append("Singleton")

    # Factory
    if any("factory" in n or n.startswith("create_") or n.startswith("criar_") for n in all_names):
        patterns.append("Factory")

    # Observer / Pub-Sub
    if any(k in all_names for k in ("subscribe", "notify", "unsubscribe", "add_listener", "emit")):
        patterns.append("Observer")

    # Repository / DAO / Banco de Dados
    if any(
        k in lower_src
        for k in ("sqlite", "psycopg", "sqlalchemy", "connect(", "cursor", "repository", "database")
    ):
        patterns.append("Database/Connection")

    # Recursão
    if any(s.is_recursive for s in structure.symbols.values()):
        patterns.append("Recursion")

    # Concorrência / Assincronismo
    if any(s.is_async for s in structure.symbols.values()) or any(
        k in lower_src for k in ("threadpoolexecutor", "threading", "asyncio", "mutex", "lock(")
    ):
        patterns.append("Concurrency/Async")

    # Tratamento de Exceções
    if any(s.has_try_except for s in structure.symbols.values()):
        patterns.append("ErrorHandling")

    # Pipeline de Análise de Dados / Pandas / NumPy
    if any(
        k in lower_src
        for k in ("pandas", "dataframe", "groupby", "sort_values", "idxmax", "numpy", "read_csv", "agg(")
    ):
        patterns.append("DataPipeline/Pandas")

    return sorted(set(patterns))


def _count_meaningful_added_lines(before: str, after: str, language: str) -> int:
    """Conta apenas linhas adicionadas de código real (ignorando comentários e brancos)."""
    before_lines = before.splitlines()
    after_lines = after.splitlines()
    added = 0
    for line in difflib.unified_diff(before_lines, after_lines, lineterm=""):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        content = line[1:].strip()
        if not content:
            continue
        if language == "python" and (
            content.startswith("#") or content.startswith('"""') or content.startswith("'''")
        ):
            continue
        if language != "python" and (
            content.startswith("//") or content.startswith("/*") or content.startswith("*")
        ):
            continue
        added += 1
    return added


def _build_ast_summary(
    file_path: str,
    after_struct: CodeStructure,
    changes: list[StructuralChange],
    patterns: list[str],
    complexity_delta: int,
) -> str:
    """Gera resumo compacto e rico da AST (sem expor o código-fonte bruto)."""
    parts: list[str] = [f"Arquivo={Path(file_path).name} ({after_struct.language})"]
    if after_struct.imports:
        parts.append("Imports=" + ", ".join(after_struct.imports[:6]))
    if patterns:
        parts.append("Padroes=" + ", ".join(patterns))
    if changes:
        desc = "; ".join(f"[{c.change_type}] {c.symbol}: {c.detail}" for c in changes[:6])
        parts.append("MudancasAST=" + desc)
    if after_struct.symbols:
        syms = ", ".join(
            f"{s.kind} {s.name}({','.join(s.params)})" if s.kind != "class" else f"class {s.name}"
            for s in list(after_struct.symbols.values())[:8]
        )
        parts.append("Simbolos=" + syms)
    if after_struct.top_level_vars:
        parts.append("Variaveis=" + ", ".join(after_struct.top_level_vars[:10]))
    if after_struct.data_keys:
        parts.append("Colunas/Chaves=" + ", ".join(after_struct.data_keys[:12]))
    if after_struct.top_level_calls:
        parts.append("Operacoes=" + ", ".join(after_struct.top_level_calls[:12]))
    if after_struct.has_arithmetic_ops:
        parts.append("CalculoAritmetico=Sim")
    parts.append(f"DeltaComplexidade={complexity_delta:+d}")
    return " | ".join(parts)


def _generate_reflective_question(
    changes: list[StructuralChange],
    patterns: list[str],
) -> str:
    """Formula pergunta cirúrgica baseada na mudança estrutural detectada."""
    if "Singleton" in patterns:
        return (
            "Detectamos a estrutura de instância única (Singleton). "
            "Explique por voz por que essa escolha arquitetural é necessária aqui e qual risco ela evita."
        )
    if "DataPipeline/Pandas" in patterns:
        return (
            "Detectamos um pipeline de análise/transformação de dados (DataFrame/Pandas). "
            "Explique por voz o que cada etapa de cálculo, agrupamento e ordenação produz."
        )
    if "Recursion" in patterns:
        return (
            "Detectamos uma chamada recursiva na AST. "
            "Explique por voz qual é o caso base e por que a recursão faz sentido nessa lógica."
        )
    if "Concurrency/Async" in patterns:
        return (
            "Detectamos execução assíncrona/concorrente na arquitetura. "
            "Explique por voz por que essa operação precisa rodar fora do fluxo bloqueante."
        )
    if changes:
        top = changes[0]
        return (
            f"Detectamos uma mudança estrutural em '{top.symbol}' ({top.detail}). "
            "Explique em até 30 segundos, por voz, o motivo técnico dessa decisão."
        )
    return "Explique por voz a decisão técnica por trás da alteração estrutural realizada."


def analyze_code_change(
    file_path: str,
    before_code: str,
    after_code: str,
    min_paste_lines: int = DEFAULT_CONFIG.min_paste_lines,
    min_complexity_delta: int = DEFAULT_CONFIG.min_complexity_delta,
) -> ASTAnalysisResult:
    """Executa os Passos 2 e 3: extrai AST antes/depois e filtra mudanças vitais."""
    ext = Path(file_path).suffix.lower()
    lang = _detect_language(file_path)

    if ext in IGNORED_EXTENSIONS or (ext and ext not in SUPPORTED_CODE_EXTENSIONS):
        return ASTAnalysisResult(
            file_path=file_path,
            language=lang,
            is_vital_change=False,
            ignored_reason=f"Arquivo ignorado pelo filtro de configuração/extensão ({ext or 'sem extensão'}).",
            primary_category="ignored_config",
            changes=[],
            detected_patterns=[],
            complexity_before=0,
            complexity_after=0,
            complexity_delta=0,
            added_code_lines=0,
            ast_summary="",
            ast_vocabulary=[],
            reflective_question="",
        )

    before_struct = extract_structure(before_code, file_path)
    after_struct = extract_structure(after_code, file_path)
    added_lines = _count_meaningful_added_lines(before_code, after_code, lang)

    if after_struct.parse_error:
        return ASTAnalysisResult(
            file_path=file_path,
            language=lang,
            is_vital_change=False,
            ignored_reason=f"Código incompleto/erro de sintaxe durante edição ({after_struct.parse_error}).",
            primary_category="syntax_incomplete",
            changes=[],
            detected_patterns=[],
            complexity_before=before_struct.total_complexity,
            complexity_after=after_struct.total_complexity,
            complexity_delta=0,
            added_code_lines=added_lines,
            ast_summary="",
            ast_vocabulary=[],
            reflective_question="",
        )

    changes: list[StructuralChange] = []

    # 1. Novas classes ou alteração de herança / atributos estruturais
    for key, sym in after_struct.symbols.items():
        if key not in before_struct.symbols:
            if sym.kind == "class":
                changes.append(
                    StructuralChange(
                        change_type="new_class",
                        symbol=sym.name,
                        detail=f"Nova classe criada (bases={sym.bases or ['object']}, attrs={sym.attributes})",
                        severity="high",
                    )
                )
            else:
                sev = "high" if (sym.complexity >= 3 or sym.line_count >= 6 or sym.is_recursive) else "medium"
                changes.append(
                    StructuralChange(
                        change_type="new_function" if sym.kind == "function" else "new_method",
                        symbol=f"{sym.parent}.{sym.name}" if sym.parent else sym.name,
                        detail=f"Novo(a) {sym.kind} com parâmetros ({', '.join(sym.params)}) e complexidade {sym.complexity}",
                        severity=sev,
                    )
                )
        else:
            prev = before_struct.symbols[key]
            if sym.kind == "class" and (sym.bases != prev.bases or sym.attributes != prev.attributes):
                changes.append(
                    StructuralChange(
                        change_type="class_architecture_changed",
                        symbol=sym.name,
                        detail=f"Herança/atributos alterados (bases: {prev.bases}->{sym.bases}; attrs: {prev.attributes}->{sym.attributes})",
                        severity="high",
                    )
                )
            if sym.kind != "class" and sym.params != prev.params:
                changes.append(
                    StructuralChange(
                        change_type="signature_changed",
                        symbol=f"{sym.parent}.{sym.name}" if sym.parent else sym.name,
                        detail=f"Assinatura alterada: ({', '.join(prev.params)}) -> ({', '.join(sym.params)})",
                        severity="high",
                    )
                )
            if sym.complexity - prev.complexity >= min_complexity_delta:
                changes.append(
                    StructuralChange(
                        change_type="complexity_spike",
                        symbol=f"{sym.parent}.{sym.name}" if sym.parent else sym.name,
                        detail=f"Complexidade ciclomática subiu de {prev.complexity} para {sym.complexity}",
                        severity="high",
                    )
                )
            if sym.has_try_except and not prev.has_try_except:
                changes.append(
                    StructuralChange(
                        change_type="error_handling_added",
                        symbol=f"{sym.parent}.{sym.name}" if sym.parent else sym.name,
                        detail="Adicionado bloco de tratamento de exceções",
                        severity="medium",
                    )
                )

    # 2. Novos padrões arquiteturais introduzidos
    new_patterns = sorted(set(after_struct.detected_patterns) - set(before_struct.detected_patterns))
    for pat in new_patterns:
        changes.append(
            StructuralChange(
                change_type="architectural_pattern",
                symbol=pat,
                detail=f"Padrão arquitetural detectado na AST: {pat}",
                severity="high",
            )
        )

    # 3. Inserção estrutural em massa (Ctrl+V com conteúdo AST real: símbolos OU chamadas/operações top-level)
    has_ast_content = bool(
        after_struct.symbols
        or after_struct.top_level_calls
        or after_struct.top_level_vars
        or after_struct.total_complexity > 0
    )
    if added_lines >= min_paste_lines and has_ast_content:
        changes.append(
            StructuralChange(
                change_type="bulk_structural_insert",
                symbol=Path(file_path).name,
                detail=f"Inserção em bloco de {added_lines} linhas de código estrutural",
                severity="high",
            )
        )

    complexity_delta = after_struct.total_complexity - before_struct.total_complexity

    # Regra de corte determinística: apenas comentários/espaços/formatação -> NÃO dispara alerta
    is_vital = bool(changes) or (complexity_delta >= min_complexity_delta)
    ignored_reason = None if is_vital else "Apenas alteração cosmética, comentário ou ajuste trivial sem impacto na AST."

    primary_category = "non_structural"
    if new_patterns:
        primary_category = f"pattern_{new_patterns[0].lower().replace('/', '_')}"
    elif changes:
        primary_category = changes[0].change_type
    elif is_vital:
        primary_category = "complexity_increase"

    # Vocabulário técnico para melhorar o Whisper (brw.md §6c)
    vocab = sorted(set(after_struct.identifiers + after_struct.detected_patterns + after_struct.imports))[:40]
    ast_summary = (
        _build_ast_summary(file_path, after_struct, changes, after_struct.detected_patterns, complexity_delta)
        if is_vital
        else ""
    )
    question = _generate_reflective_question(changes, after_struct.detected_patterns) if is_vital else ""

    return ASTAnalysisResult(
        file_path=file_path,
        language=lang,
        is_vital_change=is_vital,
        ignored_reason=ignored_reason,
        primary_category=primary_category,
        changes=changes,
        detected_patterns=after_struct.detected_patterns,
        complexity_before=before_struct.total_complexity,
        complexity_after=after_struct.total_complexity,
        complexity_delta=complexity_delta,
        added_code_lines=added_lines,
        ast_summary=ast_summary,
        ast_vocabulary=vocab,
        reflective_question=question,
    )


def analyze_git_working_tree(repo_path: str | Path) -> list[ASTAnalysisResult]:
    """Lê arquivos modificados no Git local (HEAD vs working tree) e aplica AST Diff."""
    repo = Path(repo_path).resolve()
    cmd = ["git", "-C", str(repo), "status", "--porcelain"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return []

    results: list[ASTAnalysisResult] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        rel_path = line[3:].strip().strip('"')
        full_path = repo / rel_path
        if not full_path.is_file():
            continue
        try:
            after_code = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        show_proc = subprocess.run(
            ["git", "-C", str(repo), "show", f"HEAD:{rel_path}"],
            capture_output=True,
            text=True,
            check=False,
        )
        before_code = show_proc.stdout if show_proc.returncode == 0 else ""
        results.append(analyze_code_change(rel_path, before_code, after_code))
    return results
