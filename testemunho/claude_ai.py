"""Análise opcional via Claude API (uma chamada por tarefa, resultado em cache).
Nunca gera falas: apenas classifica trechos já transcritos e descreve o estilo da referência."""
import base64, json, os
from pathlib import Path
from . import config

PHASES = ["antes", "virada", "depois", "chamada"]


def available():
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        return False
    try:
        import anthropic  # noqa
        return True
    except ImportError:
        return False


def _call(content, schema, max_tokens=8000):
    import anthropic
    client = anthropic.Anthropic()
    resp = client.beta.messages.create(
        model=config.CLAUDE_MODEL, max_tokens=max_tokens,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": content}])
    if resp.stop_reason == "refusal":
        raise RuntimeError("A IA recusou a solicitação.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Resposta da IA truncada (max_tokens).")
    return json.loads(next(b.text for b in resp.content if b.type == "text"))


def analyze_narrative(units, cache_dir):
    cache = Path(cache_dir) / "claude_narrativa.json"
    key = str(hash(tuple(u["text"] for u in units)))
    if cache.exists():
        d = json.loads(cache.read_text())
        if d.get("_key") == key:
            return d
    lines = "\n".join(f"{u['id']}|{u['start']:.1f}s|{u['text']}" for u in units)
    schema = {"type": "object", "additionalProperties": False, "required": ["unidades", "gancho_id", "resumo"],
              "properties": {
                  "resumo": {"type": "string"}, "gancho_id": {"type": "integer"},
                  "unidades": {"type": "array", "items": {
                      "type": "object", "additionalProperties": False,
                      "required": ["id", "fase", "nota", "impacto", "dispensavel", "motivo"],
                      "properties": {"id": {"type": "integer"}, "fase": {"type": "string", "enum": PHASES},
                                     "nota": {"type": "integer"}, "impacto": {"type": "boolean"},
                                     "dispensavel": {"type": "boolean"}, "motivo": {"type": "string"}}}}}}
    prompt = (
        "Você é editor de vídeos de testemunhos cristãos. Abaixo está a transcrição de um testemunho "
        "dividida em trechos (id|início|texto). Para CADA trecho classifique: fase da história "
        "(antes=luta/problema, virada=encontro com a fé, depois=transformação, chamada=mensagem final ao público), "
        "nota 0-10 de valor para a edição (clareza, emoção, importância para a história), se é frase de impacto, "
        "se é dispensável (repetição, muleta, desvio) e um motivo curto (até 8 palavras). Indique em gancho_id o "
        "trecho mais forte para abrir o vídeo. Não reescreva nem invente falas. resumo: 1 frase.\n\n" + lines)
    d = _call([{"type": "text", "text": prompt}], schema, max_tokens=4000 + 60 * len(units))
    d["_key"] = key
    cache.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return d


def analyze_reference_style(frame_paths, local_profile, cache_dir):
    cache = Path(cache_dir) / "claude_referencia.json"
    if cache.exists():
        return json.loads(cache.read_text())
    schema = {"type": "object", "additionalProperties": False,
              "required": ["estilo_edicao", "tipografia", "construcao_narrativa", "imagens_apoio",
                           "trilha", "legenda_maiusculas", "observacoes"],
              "properties": {k: {"type": "string"} for k in
                             ["estilo_edicao", "tipografia", "construcao_narrativa", "imagens_apoio", "trilha", "observacoes"]}
              | {"legenda_maiusculas": {"type": "boolean"}}}
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(Path(p).read_bytes()).decode()}}
               for p in frame_paths]
    content.append({"type": "text", "text":
                    "Quadros em ordem de um vídeo de referência (testemunho/produção televisiva cristã). "
                    "Métricas locais: " + json.dumps({k: local_profile[k] for k in
                    ("duration", "cuts_per_min", "shot_avg", "motion", "color", "caption_position", "audio")}) +
                    "\nDescreva em português, de forma objetiva (1-2 frases cada): estilo de edição, tipografia das "
                    "legendas/textos, construção narrativa, uso de imagens de apoio, trilha sugerida, observações. "
                    "legenda_maiusculas: se os textos na tela estão em caixa alta."})
    d = _call(content, schema, max_tokens=3000)
    cache.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return d
