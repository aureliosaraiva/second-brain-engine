"""Cache versionado de embeddings — o que faz o índice sobreviver ao container.

O índice (`.claude/data/memory.db`, ~330 MB) não cabe no git: passa do limite de
100 MB por arquivo do GitHub e muda inteiro a cada reindexação. E na cloud
`.claude/data/` zera a cada sessão. Sem cache, reconstruir o índice custa ~28 min
de CPU, quase tudo calculando os vetores das ~60 mil fatias de reunião e release.

O que muda pouco é exatamente o que custa caro: texto de reunião e release antigas
não muda, então o vetor dele também não. Este módulo guarda esses vetores em
`state/embeddings/<grupo>.npz`, um arquivo por fonte e mês, chaveados pelo sha256
do texto que vai ao modelo. O indexador consulta o cache antes de chamar o modelo.

- Só `_normalized/` entra no cache. O resto do cofre (~2 mil fatias, muda todo dia)
  é recalculado na hora: ~1 min, e não gera diff binário diário.
- `float16`: metade do tamanho; o erro de arredondamento no cosseno é ~1e-3, abaixo
  de qualquer diferença que o ranking enxerga.
- **Só o perfil `trabalho` grava** (`SECOND_BRAIN_PROFILE`). Duas contas calculando o
  mesmo vetor em CPUs diferentes podem divergir no último bit, e o mesmo `.npz`
  binário editado pelos dois lados é conflito sem merge possível. A conta P lê.
- O cache é do modelo: `meta.json` guarda qual, e cache de outro modelo é ignorado.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np

from sb_paths import profile, vault_root  # noqa: E402

ROOT = vault_root()
DIR = ROOT / "state" / "embeddings"
META = DIR / "meta.json"

_REUNIAO = re.compile(r"^_normalized/reunioes/(?P<fonte>[^/]+)/(?P<mes>\d{4}-\d{2})/")
_RELEASE = re.compile(r"^_normalized/releases/[^/]+/(?P<mes>\d{4}-\d{2})\.md$")


def grupo_de(rel_path: str) -> str | None:
    """Em que arquivo de cache a fatia mora — ou None, se não é cacheada."""
    m = _REUNIAO.match(rel_path)
    if m:
        return f"reunioes-{m.group('fonte')}-{m.group('mes')}"
    m = _RELEASE.match(rel_path)
    if m:
        return f"releases-{m.group('mes')}"
    return None


def chave(texto: str) -> bytes:
    return hashlib.sha256(texto.encode("utf-8")).digest()[:16]


def pode_gravar() -> bool:
    # Vault montado somente leitura (o servidor MCP): reaproveita o cache e não
    # grava. Os vetores novos ficam só no índice local.
    if not os.access(DIR if DIR.exists() else DIR.parent, os.W_OK):
        return False
    return profile() == "trabalho"


class Cache:
    def __init__(self, modelo: str):
        self.modelo = modelo
        self.valido = False
        try:
            meta = json.loads(META.read_text(encoding="utf-8"))
            self.valido = meta.get("modelo") == modelo
        except (FileNotFoundError, json.JSONDecodeError):
            self.valido = not DIR.exists() or not any(DIR.glob("*.npz"))
        self._carregados: dict[str, dict[bytes, np.ndarray]] = {}
        self._usados: dict[str, dict[bytes, np.ndarray]] = {}
        self.acertos = 0
        self.faltas = 0

    def _grupo(self, nome: str) -> dict[bytes, np.ndarray]:
        if nome not in self._carregados:
            dados: dict[bytes, np.ndarray] = {}
            arq = DIR / f"{nome}.npz"
            if self.valido and arq.exists():
                with np.load(arq) as z:
                    for k, v in zip(z["ids"], z["vecs"]):
                        dados[k.tobytes()] = v
            self._carregados[nome] = dados
        return self._carregados[nome]

    def buscar(self, grupo: str, texto: str):
        v = self._grupo(grupo).get(chave(texto))
        if v is None:
            self.faltas += 1
            return None
        self.acertos += 1
        self._usados.setdefault(grupo, {})[chave(texto)] = v
        return v.astype(np.float32).tolist()

    def guardar(self, grupo: str, texto: str, vetor) -> None:
        self._usados.setdefault(grupo, {})[chave(texto)] = np.asarray(vetor, dtype=np.float16)

    def gravar(self, podar: bool = False) -> int:
        """Persiste os grupos cujo conjunto de chaves mudou. Devolve quantos gravou.

        Sem `podar` (incremental), só acrescenta: um arquivo que o incremental pulou não
        consultou o cache, e as chaves dele não podem sumir por isso. Com `podar`
        (rebuild completo, que percorre tudo), o grupo fica exatamente com o que foi
        usado — é aí que trecho de reunião reprocessada sai do cache.
        """
        if not pode_gravar():
            return 0
        DIR.mkdir(parents=True, exist_ok=True)
        gravados = 0
        alvo = set(self._usados)
        if podar and self.valido:
            alvo |= {a.stem for a in DIR.glob("*.npz")}
        for nome in sorted(alvo):
            antigo = self._grupo(nome) if self.valido else {}
            usados = dict(self._usados.get(nome, {}))
            if not podar:
                usados = {**antigo, **usados}
            if set(usados) == set(antigo):
                continue
            arq = DIR / f"{nome}.npz"
            if not usados:
                if arq.exists():
                    arq.unlink()
                    gravados += 1
                continue
            ids = sorted(usados)
            # Chave como matriz uint8 (N×16), nunca dtype "S16": string de tamanho
            # fixo do numpy corta byte nulo no fim, e 1 em 256 hashes termina em
            # \x00 — medido: 229 de 60 mil vetores recalculados a cada execução.
            np.savez(arq, ids=np.frombuffer(b"".join(ids), dtype=np.uint8).reshape(-1, 16),
                     vecs=np.stack([usados[k] for k in ids]).astype(np.float16))
            self._carregados[nome] = dict(usados)
            gravados += 1
        META.write_text(json.dumps({"modelo": self.modelo, "dtype": "float16"}, indent=2) + "\n",
                        encoding="utf-8")
        return gravados
