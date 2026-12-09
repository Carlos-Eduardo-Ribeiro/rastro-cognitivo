"""Interface de linha de comando (CLI) do Rastro Cognitivo (Edge AI Edition)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.config import DEFAULT_CONFIG
from src.core.ast_analyzer import analyze_code_change, analyze_git_working_tree
from src.core.hardware_profiler import select_edge_profile
from src.core.orchestrator import CognitiveTraceOrchestrator


def cmd_profile(_args: argparse.Namespace) -> int:
    profile = select_edge_profile()
    print(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from src.server.api import create_app

    app = create_app()
    print("[Rastro Cognitivo] Pré-aquecendo modelo Whisper local em background...")
    app.state.orchestrator.warmup_async()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_analyze_git(args: argparse.Namespace) -> int:
    results = analyze_git_working_tree(args.repo)
    payload = [r.to_dict() for r in results if r.is_vital_change]
    print(json.dumps({"vital_changes_count": len(payload), "changes": payload}, ensure_ascii=False, indent=2))
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    before_code = "class Database:\n    pass\n"
    after_code = (
        "class Database:\n"
        "    _instance = None\n\n"
        "    def __new__(cls):\n"
        "        if cls._instance is None:\n"
        "            cls._instance = super().__new__(cls)\n"
        "        return cls._instance\n"
    )
    orch = CognitiveTraceOrchestrator(prefer_ollama=not args.offline)
    try:
        analysis = analyze_code_change("database.py", before_code, after_code)
        print("=== PASSOS 2-3: AST DIFF DETERMINÍSTICO ===")
        print(f"Mudança vital? {analysis.is_vital_change} | Categoria: {analysis.primary_category}")
        print(f"Resumo AST: {analysis.ast_summary}")
        print(f"Vocabulário para Whisper: {analysis.ast_vocabulary}")
        print(f"Pergunta reflexiva: {analysis.reflective_question}\n")

        audio_bytes = None
        transcription = None
        if args.audio and Path(args.audio).is_file():
            audio_bytes = Path(args.audio).read_bytes()
            print(f"=== PASSO 5: ENVIANDO ÁUDIO ({args.audio}) EM BACKGROUND ===")
        else:
            transcription = (
                "Eu isolei a conexão com o banco de dados usando o padrão Singleton "
                "para evitar que a aplicação abra múltiplas conexões e estoure a memória do servidor."
            )
            print("=== PASSOS 6-8: ENVIANDO JUSTIFICATIVA EM BACKGROUND ===")

        job = orch.submit_evaluation_async(
            student_id=args.student,
            language=analysis.language,
            structural_category=analysis.primary_category,
            ast_summary=analysis.ast_summary,
            complexity_delta=analysis.complexity_delta,
            ast_vocabulary=analysis.ast_vocabulary,
            audio_bytes=audio_bytes,
            transcription_text=transcription,
        )
        print(f"IDE liberada imediatamente! Job em background: {job.job_id} (status={job.status})")
        done = orch.wait_for_job(job.job_id, timeout_s=30.0)
        print("\n=== RESULTADO FINAL ===")
        print(json.dumps(done.to_dict() if done else {}, ensure_ascii=False, indent=2))
    finally:
        orch.shutdown()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rastro-cognitivo", description="CLI do Rastro Cognitivo (Edge AI Edition)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prof = sub.add_parser("profile", help="Exibe o perfil de hardware Edge AI detectado")
    p_prof.set_defaults(func=cmd_profile)

    p_srv = sub.add_parser("serve", help="Inicia a API local (localhost) para a extensão VS Code")
    p_srv.add_argument("--host", default=DEFAULT_CONFIG.api_host)
    p_srv.add_argument("--port", type=int, default=DEFAULT_CONFIG.api_port)
    p_srv.set_defaults(func=cmd_serve)

    p_git = sub.add_parser("analyze-git", help="Analisa mudanças vitais na AST do working tree Git")
    p_git.add_argument("--repo", default=".")
    p_git.set_defaults(func=cmd_analyze_git)

    p_demo = sub.add_parser("demo", help="Executa demonstração ponta a ponta em background")
    p_demo.add_argument("--student", default="aluno_demo")
    p_demo.add_argument("--audio", default=None, help="Caminho opcional de áudio (.mp4/.wav/.flac)")
    p_demo.add_argument("--offline", action="store_true", help="Usa avaliador local determinístico sem consultar Ollama")
    p_demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
