"""Uso: python -m testemunho.cli BRUTO.mp4 REFERENCIA.mp4 -o saida.mp4 [--formato 9:16|16:9] [--res 1080] [--duracao 60]"""
import argparse, sys
from . import pipeline


def main(argv=None):
    a = argparse.ArgumentParser(description="Editor inteligente de testemunhos (linha de comando)")
    a.add_argument("bruto"); a.add_argument("referencia", nargs="?")
    a.add_argument("-o", "--saida", default="testemunho_editado.mp4")
    a.add_argument("--nome", default="")
    a.add_argument("--formato", choices=["9:16", "16:9"], default="9:16")
    a.add_argument("--res", type=int, default=1080, choices=[1080, 1440, 2160])
    a.add_argument("--duracao", type=float, default=0, help="duração alvo em segundos (0=auto)")
    a.add_argument("--musica", default="", help="arquivo de trilha, ou 'nenhuma'")
    a.add_argument("--claude", action="store_true", help="refinar análise com Claude API")
    a.add_argument("--previa", action="store_true")
    o = a.parse_args(argv)
    p = pipeline.new_project(o.nome or o.saida.rsplit("/", 1)[-1].rsplit(".", 1)[0], o.bruto, o.referencia)
    p["settings"].update(target_duration=o.duracao, format=o.formato, resolution=o.res,
                         music_path=o.musica, use_claude=o.claude)
    bar = lambda v: print(f"\r  {v * 100:5.1f}%", end="", file=sys.stderr, flush=True)
    pipeline.analyze_raw(p, bar); print(file=sys.stderr)
    pipeline.analyze_ref(p, bar); print(file=sys.stderr)
    pipeline.build_edit(p)
    pipeline.export(p, o.saida, preview=o.previa, progress=bar); print(file=sys.stderr)


if __name__ == "__main__":
    main()
