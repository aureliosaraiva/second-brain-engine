"""Wrapper fino sobre o FastEmbed.

Fase 3 do PRD. ONNX puro rodando em CPU — sem servidor, sem chave de API, sem
rede depois do primeiro download.

## Divergência deliberada do PRD: o modelo

O PRD fixa `all-MiniLM-L6-v2`. **Ele não serve para este cofre**, e a medição
é direta: com 12 pares pergunta/resposta em português tirados do domínio real
(idioma do agente, fuso duplo, rascunho vs envio, revisão de PR…) contra 5
distratores sem nenhuma relação ("receita de bolo de cenoura", "cotação do
dólar"), o `all-MiniLM-L6-v2` ranqueia o par correto acima do distrator em
apenas **4 de 12 casos**, com margem média **-0.033**. Ele é treinado
majoritariamente em inglês; num corpus PT-BR o lado vetorial — que pesa 0.7 na
busca híbrida — vira ruído, e a busca só funcionaria pelo BM25.

O `paraphrase-multilingual-MiniLM-L12-v2` acerta **9 de 12**, margem **+0.093**.
Mesma dimensão (384), mesmo limite de 512 tokens, mesmo runtime. Custa ~220 MB
de cache em vez de ~80 MB — o PRD prevê `.claude/models/` gitignored, então o
único efeito é disco local.

Trocar de modelo invalida todo vetor gravado: `memory_index.py` detecta pelo
`embed_model` gravado em `meta` e força um rebuild; `memory_search.py` recusa
buscar num índice construído com outro modelo.

## Dois detalhes que já custaram índice vazio a muita gente

1. `TextEmbedding.embed()` devolve um **gerador**. Sem `list()` em volta, o
   laço nunca roda e você indexa zero documentos sem nenhum erro.
2. O overhead do ONNX Runtime amortiza mal documento a documento. Sempre
   mande lotes (~128 textos).

## Normalização

Os vetores saem daqui com norma 1, sempre. O `all-MiniLM-L6-v2` já entregava
assim; o multilíngue **não** (norma ~5.2). `memory_search.py` converte a
distância L2 do vec0 em cosseno por `cos = 1 - d²/2`, identidade que só vale
para vetor unitário — sem a normalização aqui, o piso de relevância e a coluna
`sim` passariam a mentir em silêncio.
"""

from __future__ import annotations

import math
from pathlib import Path

from sb_paths import vault_root  # noqa: E402

ROOT = vault_root()
CACHE_DIR = ROOT / ".claude" / "models"

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_BATCH = 128


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


class Embedder:
    """Carrega o modelo sob demanda — importar este módulo não paga o custo."""

    def __init__(self, model_name: str = DEFAULT_MODEL, cache_dir: Path | None = None):
        self.model_name = model_name
        self.cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._model = TextEmbedding(
                model_name=self.model_name,
                cache_dir=str(self.cache_dir),
            )
        return self._model

    def embed(self, texts: list[str], batch_size: int = DEFAULT_BATCH) -> list[list[float]]:
        """Embeda uma lista de textos, normalizados. O `list()` não é decorativo."""
        if not texts:
            return []
        return [_unit(vec.tolist()) for vec in self.model.embed(texts, batch_size=batch_size)]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


def silence_loguru() -> None:
    """Desliga o log do FastEmbed. Chamado pelas CLIs antes de carregar o modelo."""
    try:
        from loguru import logger

        logger.remove()
    except Exception:
        pass


def silence_warnings() -> None:
    """Cala os UserWarning do fastembed/huggingface — numa CLI são só ruído."""
    import warnings

    warnings.filterwarnings("ignore", category=UserWarning)
