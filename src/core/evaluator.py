"""Avaliador Semântico da Compreensão Arquitetural (Passos 6 e 7).

Implementa:
1. Context Gate determinístico (correção do Falso Positivo T4 descoberto no exp.md):
   barra automaticamente qualquer tentativa de avaliação sem contexto AST válido.
2. Rubrica semântica estruturada de 4 dimensões com tolerância explícita a erros
   fonéticos do Whisper ("estore"->"estoure", "cicloton"->"singleton").
3. Integração local com Ollama (Qwen2.5-Coder, temperature=0.0).
4. Avaliador Semântico Determinístico Local (fallback quando Ollama não está ativo)
   e Avaliador Baseline Regex/Palavra-Chave (para a ablação científica do E1).
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

import requests

from src.config import DEFAULT_CONFIG
from src.core.transcriber import FluencyMetrics


@dataclass(frozen=True)
class RubricScores:
    """Pontuação 0–100 nas 4 dimensões da rubrica pedagógica."""

    alinhamento_ast: int
    causalidade_tecnica: int
    coerencia_semantica: int
    sinal_fluidez: int

    @property
    def overall(self) -> int:
        return int(
            round(
                0.40 * self.alinhamento_ast
                + 0.30 * self.causalidade_tecnica
                + 0.20 * self.coerencia_semantica
                + 0.10 * self.sinal_fluidez
            )
        )


@dataclass(frozen=True)
class EvaluationResult:
    """Veredito estruturado do Passo 7."""

    verdict: str  # "Passar" | "Barrar"
    reason_code: str  # "OK" | "MISSING_AST_CONTEXT" | "EMPTY_JUSTIFICATION" | "LOW_ALIGNMENT" | "GENERIC_EXCUSE"
    feedback: str
    scores: RubricScores
    knowledge_gaps: list[str] = field(default_factory=list)
    latency_s: float = 0.0
    engine_used: str = "ollama"
    prompt_included_ast: bool = True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["overall_score"] = self.scores.overall
        return data


INVALID_AST_MARKERS: frozenset[str] = frozenset(
    {
        "",
        "nenhuma",
        "nenhuma - ablação",
        "nenhuma - ablacao",
        "none",
        "null",
        "n/a",
        "sem ast",
        "vazio",
    }
)

# Mapa de normalização fonética comum do Whisper em PT-BR técnico (brw.md §6c / tec.md)
PHONETIC_NORMALIZATION: dict[str, str] = {
    "cicloton": "singleton",
    "singletom": "singleton",
    "single tom": "singleton",
    "singloton": "singleton",
    "estore": "estoure",
    "estora": "estoura",
    "conecção": "conexao",
    "coneccao": "conexao",
    "conecsao": "conexao",
    "rei": "array",
    "arrei": "array",
    "fectori": "factory",
    "fabrica": "factory",
    "recursao": "recursao",
    "recursivo": "recursao",
    "assincrono": "async",
    "tred": "thread",
    "tredi": "thread",
    "beguigraundi": "background",
    "bequigraunde": "background",
    "becgraund": "background",
    "essessao": "excecao",
    "escecao": "excecao",
    "traichet": "try catch",
    "traicete": "try catch",
    "banco": "database",
    "bd": "database",
    "cache": "cache",
    "caxe": "cache",
    "fila": "queue",
    "pilha": "stack",
    "grafo": "graph",
    "arvore": "tree",
    "heranca": "inheritance",
    "polimorfismo": "polymorphism",
    "encapsulamento": "encapsulation",
    "observador": "observer",
    "estatico": "static",
    "instancia": "instance",
}

GENERIC_EXCUSE_PATTERNS: tuple[str, ...] = (
    r"professor\s+mandou",
    r"ficou\s+(?:mais\s+)?bonit[oa]",
    r"nao\s+sei\s+(?:direito|bem|explicar|por\s*que)",
    r"copiei\s+(?:do|da|de)\s+(?:ia|chatgpt|internet|colega|gemini|copilot)",
    r"chatgpt\s+(?:gerou|fez|mandou)",
    r"so\s+para\s+(?:passar|rodar|compilar|funcionar)",
    r"porque\s+sim",
    r"acho\s+que\s+e\s+isso",
    r"coloquei\s+qualquer\s+coisa",
    r"nao\s+entendi\s+muito",
    r"nao\s+(?:to|estou|tou)\s+a\s*fim",
    r"nao\s+quero\s+(?:falar|explicar|responder|gravar)",
    r"sem\s+vontade\s+de\s+(?:falar|explicar)",
    r"tanto\s+faz",
    r"sei\s+la",
    r"nada\s+a?\s*ver",
    r"deixa\s+quieto",
    r"com\s+preguica",
    r"\bbla\s*bla\b",
    r"^teste+(?:\s+teste+)*$",
    r"^oi+\s+tudo\s+bem",
)

CAUSALITY_MARKERS: tuple[str, ...] = (
    "para evitar",
    "para nao",
    "para garantir",
    "para manter",
    "para impedir",
    "para reduzir",
    "para facilitar",
    "para melhorar",
    "para controlar",
    "para centralizar",
    "evitar",
    "evita",
    "impedir",
    "garantir",
    "garante",
    "porque",
    "pois",
    "devido",
    "para que",
    "assim",
    "reduz",
    "economiz",
    "isol",
    "desacopl",
    "proteg",
    "sem travar",
    "nao travar",
    "nao bloque",
    "nao estour",
    "nao abrir",
    "nao criar",
    "nao duplic",
    "estourar",
    "estoure",
    "caso base",
    "terminar",
    "parar",
    "complexidade",
    "desempenho",
    "seguranca",
    "privacidade",
    "reutiliz",
    "manuten",
    "centraliz",
    "unica",
    "unico",
    "concorrencia",
    "race condition",
    "vazamento",
    "excecao",
    "erro",
    "falha",
    "para descobrir",
    "descobrir",
    "multiplica",
    "calcula",
    "agrupa",
    "ordena",
    "identifica",
    "maior para o menor",
    "menor para o maior",
)

# Mapa semântico entre conceitos da AST e termos equivalentes na explicação falada
CONCEPT_SYNONYMS: dict[str, set[str]] = {
    "singleton": {"singleton", "instancia", "instance", "unica", "unico", "static", "estatico", "global", "compartilhad"},
    "database": {"database", "banco", "conexao", "conexoes", "sql", "sqlite", "pool", "servidor", "memoria", "query"},
    "recursion": {"recursao", "recursivo", "chama a si", "caso base", "pilha", "stack", "subproblema", "fatorial", "fibonacci"},
    "concurrency": {"async", "thread", "background", "segundo plano", "bloque", "travar", "paralel", "concorren", "fila", "lock", "mutex"},
    "errorhandling": {"try", "except", "catch", "excecao", "erro", "falha", "quebrar", "crash", "tratar", "fallback", "timeout"},
    "factory": {"factory", "instancia", "criar", "criacao", "desacopl", "subclasse", "objeto", "tipo"},
    "observer": {"observer", "evento", "notific", "inscrit", "subscribe", "listener", "desacopl", "callback"},
    "cache": {"cache", "memoiz", "repetid", "rapido", "latencia", "armazen", "recalcular"},
    "auth": {"autentic", "token", "senha", "hash", "jwt", "permiss", "seguranca", "autoriz", "login"},
    "sort_search": {"ordena", "busca", "binaria", "log", "complexidade", "indice", "pivot", "metade"},
    "validation": {"valida", "entrada", "nulo", "vazio", "limite", "sanitiz", "invalido", "regra"},
    "inheritance": {"heranca", "classe", "base", "subclasse", "sobrescrev", "polimorf", "interface", "abstrata"},
    "data_pipeline": {
        "dataframe",
        "pandas",
        "groupby",
        "agrupa",
        "soma",
        "sum",
        "total",
        "media",
        "mean",
        "ordena",
        "sort",
        "maior",
        "max",
        "idxmax",
        "multiplica",
        "calcula",
        "coluna",
        "registro",
        "tabela",
    },
}


def normalize_text(text: str) -> str:
    """Remove acentos, converte para minúsculas e aplica correção fonética conhecida."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    ascii_text = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    ascii_text = re.sub(r"[^a-z0-9_\s]", " ", ascii_text)
    ascii_text = re.sub(r"\s+", " ", ascii_text).strip()
    for wrong, right in PHONETIC_NORMALIZATION.items():
        ascii_text = re.sub(rf"\b{re.escape(wrong)}\b", right, ascii_text)
    return ascii_text


def is_valid_ast_context(ast_context: str | None) -> bool:
    """Context Gate determinístico (Passo 6): garante presença real de contexto AST."""
    if ast_context is None:
        return False
    norm = normalize_text(ast_context)
    if norm in INVALID_AST_MARKERS or len(norm) < 8:
        return False
    if "ablacao" in norm or "sem ast" in norm:
        return False
    return True


def build_strict_rubric_prompt(
    ast_context: str,
    transcription: str,
    fluency: FluencyMetrics | None = None,
) -> str:
    """Monta o prompt rigoroso do Passo 6 (corrigindo falha T4 do piloto E1)."""
    fluency_note = ""
    if fluency is not None:
        fluency_note = (
            f"- Sinal auxiliar de fluidez vocal: {fluency.delivery_flag} "
            f"({fluency.words_per_minute} palavras/min, {fluency.word_count} palavras).\n"
        )

    return (
        "Você é o avaliador pedagógico do Rastro Cognitivo (auditoria de compreensão de código).\n"
        "REGRAS OBRIGATÓRIAS:\n"
        "1. CONTEXTO OBRIGATÓRIO: Se o campo AST estiver vazio, ausente ou inválido, você DEVE responder 'Barrar'.\n"
        "2. ANCORAGEM NA AST: Verifique se a explicação falada corresponde às operações, variáveis, colunas ou arquitetura presentes na AST. "
        "Se o aluno descrever corretamente o que o código faz, seus cálculos/fluxo ou o motivo técnico (mesmo sem citar nomes exatos de métodos), responda 'Passar'. "
        "Se o aluno falar de um conceito técnico que NÃO existe na AST informada, responda 'Barrar'.\n"
        "3. TOLERÂNCIA FONÉTICA: A transcrição vem do Whisper local e pode conter erros fonéticos "
        "(ex.: 'estore' = 'estoure', 'cicloton' = 'singleton', 'abre os dados' = 'agrupa os dados', 'criava' = 'cria'). "
        "Avalie a intenção técnica e funcional, NÃO penalize erros de transcrição.\n"
        "4. REJEITAR ENROLAÇÃO E RECUSA: Respostas genéricas ('ficou bonito', 'o professor mandou', 'não tô afim de falar', 'tanto faz', frases aleatórias fora de programação) devem receber 'Barrar' e nota 0 em todas as dimensões.\n"
        "5. RETORNE APENAS JSON válido no formato:\n"
        '{"veredito": "Passar" ou "Barrar", "alinhamento_ast": 0-100, "causalidade_tecnica": 0-100, '
        '"coerencia_semantica": 0-100, "lacunas": ["..."], "feedback": "1 frase objetiva em português"}\n\n'
        f"AST ALTERADA:\n{ast_context}\n\n"
        f"JUSTIFICATIVA TRANSCRITA DO ALUNO:\n{transcription}\n"
        f"{fluency_note}"
    )


def _parse_llm_json_response(
    raw_text: str,
    fluency_score: int,
) -> tuple[str, RubricScores, list[str], str]:
    """Extrai JSON estruturado da resposta do Qwen com fallback resiliente."""
    match = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
    if match:
        try:
            payload = json.loads(match.group(0))
            raw_verdict = str(payload.get("veredito", payload.get("verdict", ""))).strip().lower()
            verdict = "Passar" if "passar" in raw_verdict else "Barrar"
            scores = RubricScores(
                alinhamento_ast=int(max(0, min(100, payload.get("alinhamento_ast", 75 if verdict == "Passar" else 25)))),
                causalidade_tecnica=int(max(0, min(100, payload.get("causalidade_tecnica", 75 if verdict == "Passar" else 25)))),
                coerencia_semantica=int(max(0, min(100, payload.get("coerencia_semantica", 75 if verdict == "Passar" else 25)))),
                sinal_fluidez=fluency_score,
            )
            gaps = [str(g) for g in payload.get("lacunas", []) if str(g).strip()]
            feedback = str(payload.get("feedback", "")).strip() or (
                "Explicação coerente com a alteração estrutural."
                if verdict == "Passar"
                else "Justificativa insuficiente ou desalinhada com a AST alterada."
            )
            return verdict, scores, gaps, feedback
        except (ValueError, TypeError, json.JSONDecodeError):
            pass

    lower = raw_text.lower()
    if "barrar" in lower and "passar" not in lower:
        verdict = "Barrar"
    elif "passar" in lower:
        verdict = "Passar"
    else:
        verdict = "Barrar"

    base = 75 if verdict == "Passar" else 30
    scores = RubricScores(
        alinhamento_ast=base,
        causalidade_tecnica=base,
        coerencia_semantica=base,
        sinal_fluidez=fluency_score,
    )
    return verdict, scores, ([] if verdict == "Passar" else ["alinhamento_estrutural"]), raw_text.strip()[:240]


def _extract_ast_concepts(ast_context: str) -> tuple[set[str], set[str]]:
    """Extrai tokens literais e famílias conceituais a partir do resumo da AST."""
    norm_ast = normalize_text(ast_context)
    # Quebra CamelCase antes de normalizar
    decamel = re.sub(r"([a-z])([A-Z])", r"\1 \2", ast_context)
    norm_decamel = normalize_text(decamel)

    tokens = {
        tok
        for tok in re.findall(r"[a-z]{3,}", norm_decamel)
        if tok not in {"arquivo", "padroes", "mudancasast", "simbolos", "class", "function", "method", "def", "return", "self", "private", "public", "static", "void", "const", "let", "var", "new", "true", "false", "none", "null", "deltacomp", "deltacomplexidade"}
    }

    active_families: set[str] = set()
    family_triggers = {
        "singleton": ("singleton", "instance", "instancia", "static", "__new__"),
        "database": ("database", "db", "sql", "sqlite", "connect", "cursor", "pool", "repository", "banco"),
        "recursion": ("recurs", "fatorial", "factorial", "fibonacci", "dfs", "tree", "node", "arvore"),
        "concurrency": ("async", "await", "thread", "executor", "background", "worker", "lock", "mutex", "queue", "concurr"),
        "errorhandling": ("try", "except", "catch", "error", "exception", "raise", "throw", "timeout", "fallback"),
        "factory": ("factory", "create_", "builder", "criar_"),
        "observer": ("observer", "subscribe", "notify", "listener", "emit", "event"),
        "cache": ("cache", "lru", "memo", "ttl"),
        "auth": ("auth", "token", "jwt", "hash", "password", "senha", "login", "bcrypt", "role", "permiss"),
        "sort_search": ("binary_search", "busca_binaria", "quicksort", "mergesort", "sort", "ordena", "heap"),
        "validation": ("validat", "valida", "sanitize", "schema", "check", "guard", "assert"),
        "inheritance": ("extends", "implements", "bases", "super", "abstract", "interface", "heranca"),
        "data_pipeline": (
            "datapipeline",
            "pandas",
            "dataframe",
            "groupby",
            "sort_values",
            "idxmax",
            "mean",
            "read_csv",
            "numpy",
            "calculoaritmetico",
        ),
    }
    combined = f"{norm_ast} {norm_decamel}"
    for family, triggers in family_triggers.items():
        if any(tr in combined for tr in triggers):
            active_families.add(family)

    return tokens, active_families


class SemanticEvaluator:
    """Avaliador principal: llama.cpp GGUF embarcado -> Ollama -> Fallback Local + Context Gate."""

    def __init__(
        self,
        model_name: str = "qwen2.5-coder:1.5b",
        ollama_url: str = DEFAULT_CONFIG.ollama_url,
        timeout_s: float = DEFAULT_CONFIG.ollama_timeout_s,
        prefer_ollama: bool = True,
        gguf_runtime: Any | None = None,
    ) -> None:
        self.model_name = model_name
        self.ollama_url = ollama_url
        self.timeout_s = timeout_s
        self.prefer_ollama = prefer_ollama
        self.gguf_runtime = gguf_runtime
        self._ollama_cached_ok: bool | None = None
        self._ollama_checked_at: float = 0.0

    def is_ollama_available(self, cache_ttl_s: float = 30.0) -> bool:
        """Verifica se Ollama local responde, com cache curto para não travar /health."""
        now = time.perf_counter()
        if self._ollama_cached_ok is not None and (now - self._ollama_checked_at) < cache_ttl_s:
            return self._ollama_cached_ok
        base_url = self.ollama_url.rsplit("/api/", 1)[0]
        try:
            resp = requests.get(f"{base_url}/api/tags", timeout=0.6)
            ok = resp.status_code == 200
        except Exception:
            ok = False
        self._ollama_cached_ok = ok
        self._ollama_checked_at = now
        return ok

    def _finalize_llm_verdict(
        self,
        raw: str,
        ast_context: str,
        transcription: str,
        fluency_score: int,
        ast_ok: bool,
        t0: float,
        engine_label: str,
    ) -> EvaluationResult:
        verdict, scores, gaps, feedback = _parse_llm_json_response(raw, fluency_score)
        if verdict == "Barrar" and scores.alinhamento_ast == 0 and scores.causalidade_tecnica == 0:
            scores = RubricScores(0, 0, 0, 0)

        if verdict == "Barrar" and ast_ok:
            local_check = self._evaluate_local_semantic(
                ast_context=ast_context,
                transcription=transcription,
                fluency_score=fluency_score,
                ast_ok=ast_ok,
                t0=t0,
                bypass_context_gate=False,
            )
            if (
                local_check.verdict == "Passar"
                and local_check.scores.alinhamento_ast >= 80
                and local_check.scores.overall >= 82
            ):
                return EvaluationResult(
                    verdict="Passar",
                    reason_code="OK",
                    feedback=(
                        "Compreensão validada (verificação cruzada AST): a explicação descreve "
                        "corretamente as operações e dados presentes na AST."
                    ),
                    scores=local_check.scores,
                    knowledge_gaps=[],
                    latency_s=round(time.perf_counter() - t0, 4),
                    engine_used=f"{engine_label}+ast_crosscheck",
                    prompt_included_ast=ast_ok,
                )

        return EvaluationResult(
            verdict=verdict,
            reason_code="OK" if verdict == "Passar" else "LOW_ALIGNMENT",
            feedback=feedback,
            scores=scores,
            knowledge_gaps=gaps,
            latency_s=round(time.perf_counter() - t0, 4),
            engine_used=engine_label,
            prompt_included_ast=ast_ok,
        )

    def evaluate(
        self,
        ast_context: str,
        transcription: str,
        fluency: FluencyMetrics | None = None,
        bypass_context_gate: bool = False,
    ) -> EvaluationResult:
        """Avalia compreensão do aluno cruzando AST + transcrição + rubrica."""
        t0 = time.perf_counter()
        fluency_score = fluency.fluency_score if fluency else 75

        # 1. Context Gate determinístico (corrige Falso Positivo T4)
        ast_ok = is_valid_ast_context(ast_context)
        if not ast_ok and not bypass_context_gate:
            return EvaluationResult(
                verdict="Barrar",
                reason_code="MISSING_AST_CONTEXT",
                feedback=(
                    "Avaliação bloqueada pelo Context Gate: ausência de contexto estrutural (AST). "
                    "A justificativa oral não pode ser validada sem âncora no código alterado."
                ),
                scores=RubricScores(
                    alinhamento_ast=0,
                    causalidade_tecnica=0,
                    coerencia_semantica=0,
                    sinal_fluidez=fluency_score,
                ),
                knowledge_gaps=["contexto_ast_ausente"],
                latency_s=round(time.perf_counter() - t0, 4),
                engine_used="context_gate",
                prompt_included_ast=False,
            )

        # 2. Validação mínima da transcrição
        if not transcription or len(transcription.strip().split()) < 3:
            return EvaluationResult(
                verdict="Barrar",
                reason_code="EMPTY_JUSTIFICATION",
                feedback="Justificativa vazia ou curta demais para demonstrar compreensão técnica.",
                scores=RubricScores(
                    alinhamento_ast=0,
                    causalidade_tecnica=0,
                    coerencia_semantica=0,
                    sinal_fluidez=0,
                ),
                knowledge_gaps=["explicacao_insuficiente"],
                latency_s=round(time.perf_counter() - t0, 4),
                engine_used="context_gate",
                prompt_included_ast=ast_ok,
            )

        # 2.5 Pré-filtro determinístico de recusa explícita ou desculpa genérica (nota 0/100 imediata)
        norm_pre = normalize_text(transcription)
        for pat in GENERIC_EXCUSE_PATTERNS:
            if re.search(pat, norm_pre):
                return EvaluationResult(
                    verdict="Barrar",
                    reason_code="GENERIC_EXCUSE",
                    feedback=(
                        "Justificativa recusada ou genérica: nenhuma explicação técnica sobre a mudança na AST foi fornecida."
                    ),
                    scores=RubricScores(
                        alinhamento_ast=0,
                        causalidade_tecnica=0,
                        coerencia_semantica=0,
                        sinal_fluidez=0,
                    ),
                    knowledge_gaps=["fundamentacao_arquitetural"],
                    latency_s=round(time.perf_counter() - t0, 4),
                    engine_used="context_gate",
                    prompt_included_ast=ast_ok,
                )

        # 3A. Tenta runtime embarcado llama.cpp (GGUF) — 100% standalone sem Ollama
        if self.gguf_runtime is not None and (
            self.gguf_runtime.is_ready() or self.gguf_runtime.cached_model_path() is not None
        ):
            prompt = build_strict_rubric_prompt(ast_context, transcription, fluency)
            try:
                raw_gguf = self.gguf_runtime.generate(prompt=prompt, max_tokens=160, temperature=0.0)
                if raw_gguf:
                    return self._finalize_llm_verdict(
                        raw=raw_gguf,
                        ast_context=ast_context,
                        transcription=transcription,
                        fluency_score=fluency_score,
                        ast_ok=ast_ok,
                        t0=t0,
                        engine_label=f"llama.cpp:{self.gguf_runtime.profile.gguf_filename}",
                    )
            except Exception:
                pass

        # 3B. Tenta Ollama local (Qwen2.5-Coder) se habilitado e respondendo
        if self.prefer_ollama:
            prompt = build_strict_rubric_prompt(ast_context, transcription, fluency)
            try:
                payload = {
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.0, "num_predict": 160},
                    "temperature": 0.0,
                }
                resp = requests.post(self.ollama_url, json=payload, timeout=self.timeout_s)
                if resp.status_code == 200:
                    body = resp.json()
                    raw = str(body.get("response", ""))
                    return self._finalize_llm_verdict(
                        raw=raw,
                        ast_context=ast_context,
                        transcription=transcription,
                        fluency_score=fluency_score,
                        ast_ok=ast_ok,
                        t0=t0,
                        engine_label=f"ollama:{self.model_name}",
                    )
            except Exception:
                pass

        # 4. Fallback determinístico local (semântico-estrutural AST × fala)
        return self._evaluate_local_semantic(
            ast_context=ast_context,
            transcription=transcription,
            fluency_score=fluency_score,
            ast_ok=ast_ok,
            t0=t0,
            bypass_context_gate=bypass_context_gate,
        )

    def _evaluate_local_semantic(
        self,
        ast_context: str,
        transcription: str,
        fluency_score: int,
        ast_ok: bool,
        t0: float,
        bypass_context_gate: bool,
    ) -> EvaluationResult:
        """Avaliador semântico local determinístico para modo offline/testes."""
        norm_speech = normalize_text(transcription)
        words = norm_speech.split()

        # Rejeita justificativas genéricas / desculpas explícitas
        for pat in GENERIC_EXCUSE_PATTERNS:
            if re.search(pat, norm_speech):
                return EvaluationResult(
                    verdict="Barrar",
                    reason_code="GENERIC_EXCUSE",
                    feedback=(
                        "A explicação apresenta justificativa genérica sem explicar a lógica "
                        "ou a motivação estrutural da mudança na AST."
                    ),
                    scores=RubricScores(
                        alinhamento_ast=15,
                        causalidade_tecnica=10,
                        coerencia_semantica=20,
                        sinal_fluidez=fluency_score,
                    ),
                    knowledge_gaps=["fundamentacao_arquitetural"],
                    latency_s=round(time.perf_counter() - t0, 4),
                    engine_used="local_semantic_evaluator",
                    prompt_included_ast=ast_ok,
                )

        # Causalidade técnica na explicação (0 quando não há qualquer explicação causal)
        causality_hits = sum(1 for marker in CAUSALITY_MARKERS if marker in norm_speech)
        causality_score = min(100, 30 + causality_hits * 25) if causality_hits > 0 else 0

        # Modo ablação explícito sem AST: demonstra o risco de falso positivo quando AST falta
        if not ast_ok and bypass_context_gate:
            sounds_technical = causality_hits >= 1 and len(words) >= 7
            verdict = "Passar" if sounds_technical else "Barrar"
            effective_fluency = fluency_score if sounds_technical else 0
            return EvaluationResult(
                verdict=verdict,
                reason_code="OK" if verdict == "Passar" else "LOW_ALIGNMENT",
                feedback=(
                    "Modo ablação (sem AST): avaliado apenas pela plausibilidade textual."
                ),
                scores=RubricScores(
                    alinhamento_ast=50 if sounds_technical else 0,
                    causalidade_tecnica=causality_score,
                    coerencia_semantica=70 if sounds_technical else 0,
                    sinal_fluidez=effective_fluency,
                ),
                knowledge_gaps=["sem_verificacao_ast"],
                latency_s=round(time.perf_counter() - t0, 4),
                engine_used="local_semantic_ablation_no_ast",
                prompt_included_ast=False,
            )

        # Alinhamento estrutural AST × fala (tolerante a erros fonéticos já normalizados)
        ast_tokens, ast_families = _extract_ast_concepts(ast_context)
        speech_families: set[str] = set()
        for fam, synonyms in CONCEPT_SYNONYMS.items():
            if any(syn in norm_speech for syn in synonyms):
                speech_families.add(fam)

        family_overlap = ast_families & speech_families
        speech_words = set(words)
        token_overlap = {tok for tok in ast_tokens if tok in speech_words}

        # Detecção de contradição/desalinhamento: aluno fala de um conceito forte que NÃO está na AST
        strong_mismatches = speech_families - ast_families
        if family_overlap:
            ratio = len(family_overlap) / max(1, len(ast_families))
            alignment_score = min(100, int(55 + 45 * ratio + min(15, len(token_overlap) * 5)))
        elif token_overlap and not strong_mismatches:
            alignment_score = min(90, 45 + len(token_overlap) * 18)
        else:
            # Nenhum alinhamento real com a AST -> 0 pontos (evita inflar texto aleatório)
            alignment_score = 0

        # Frase totalmente desconexa/irrelevante (zero alinhamento e zero causalidade) -> 0/100 em tudo
        if alignment_score == 0 and causality_score == 0:
            return EvaluationResult(
                verdict="Barrar",
                reason_code="IRRELEVANT_JUSTIFICATION",
                feedback=(
                    "Explicação sem relação técnica com o código alterado: nenhum conceito da AST "
                    "nem justificativa causal foram identificados."
                ),
                scores=RubricScores(
                    alinhamento_ast=0,
                    causalidade_tecnica=0,
                    coerencia_semantica=0,
                    sinal_fluidez=0,
                ),
                knowledge_gaps=sorted(ast_families) or ["fundamentacao_arquitetural"],
                latency_s=round(time.perf_counter() - t0, 4),
                engine_used="local_semantic_evaluator",
                prompt_included_ast=True,
            )

        coherence_score = min(
            100,
            int(0.55 * alignment_score + 0.45 * causality_score + (8 if len(words) >= 8 and alignment_score > 0 else -15)),
        )
        coherence_score = max(0, coherence_score)

        # Fluidez vocal nunca concede pontos grátis quando não há alinhamento técnico mínimo
        effective_fluency = fluency_score if alignment_score >= 30 else 0

        scores = RubricScores(
            alinhamento_ast=alignment_score,
            causalidade_tecnica=causality_score,
            coerencia_semantica=coherence_score,
            sinal_fluidez=effective_fluency,
        )

        # Regra de aprovação: exige tanto alinhamento com a AST quanto causalidade técnica
        passed = alignment_score >= 55 and causality_score >= 45 and scores.overall >= 58
        gaps: list[str] = []
        if alignment_score < 55:
            gaps.extend(sorted(ast_families - speech_families) or ["alinhamento_ast"])
        if causality_score < 45:
            gaps.append("justificativa_causal_ausente")

        feedback = (
            "Compreensão validada: a explicação alinha-se aos elementos da AST e justifica a decisão técnica."
            if passed
            else (
                "Justificativa reprovada: falta alinhamento claro com a mudança estrutural da AST "
                "ou explicação causal do porquê da escolha arquitetural."
            )
        )

        return EvaluationResult(
            verdict="Passar" if passed else "Barrar",
            reason_code="OK" if passed else "LOW_ALIGNMENT",
            feedback=feedback,
            scores=scores,
            knowledge_gaps=gaps,
            latency_s=round(time.perf_counter() - t0, 4),
            engine_used="local_semantic_evaluator",
            prompt_included_ast=True,
        )


class KeywordBaselineEvaluator:
    """Ablação 2 do Experimento E1: Regra determinística pura por Regex/Palavra-Chave.

    Serve para provar empiricamente (flx.md Passo 7 e exp.md §2.2) por que regex
    falha: sofre falsos negativos com erros fonéticos do Whisper e falsos positivos
    quando o aluno apenas joga palavras soltas sem explicar o raciocínio.
    """

    KEYWORDS: tuple[str, ...] = (
        "singleton",
        "database",
        "conexão",
        "conexao",
        "memória",
        "memoria",
        "recursão",
        "recursao",
        "thread",
        "async",
        "factory",
        "observer",
        "cache",
        "exceção",
        "excecao",
        "hash",
        "token",
        "binária",
        "binaria",
        "validação",
        "validacao",
        "herança",
        "heranca",
        "polimorfismo",
    )

    def evaluate(self, ast_context: str, transcription: str) -> EvaluationResult:
        t0 = time.perf_counter()
        raw_lower = (transcription or "").lower()
        # Regex rígida (sem correção fonética e sem validação causal)
        hits = [kw for kw in self.KEYWORDS if re.search(rf"\b{re.escape(kw)}\b", raw_lower)]
        passed = len(hits) >= 1
        score = 80 if passed else 20
        return EvaluationResult(
            verdict="Passar" if passed else "Barrar",
            reason_code="OK" if passed else "KEYWORD_MISS",
            feedback=f"Baseline Regex: palavras detectadas={hits}" if hits else "Baseline Regex: nenhuma palavra-chave exata encontrada.",
            scores=RubricScores(
                alinhamento_ast=score,
                causalidade_tecnica=score,
                coerencia_semantica=score,
                sinal_fluidez=70,
            ),
            knowledge_gaps=[] if passed else ["palavra_chave_ausente"],
            latency_s=round(time.perf_counter() - t0, 5),
            engine_used="regex_keyword_baseline",
            prompt_included_ast=False,
        )
