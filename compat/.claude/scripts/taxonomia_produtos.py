"""Taxonomia de produto do supermercado — as regras semente.

A autoridade é a aba `produtos` da planilha-ledger, pelo mesmo motivo da aba
`categorias` existir: regra de classificação muda toda semana no começo, e
exigir um commit para cada correção mata o hábito. Isto aqui é a **semente** —
o que sobe para a aba na primeira vez, e o que vale enquanto a aba não existir.

Prioridade por faixa, como no ledger: acrescentar regra no meio de uma faixa
não obriga a renumerar o resto. E a ordem importa mais do que parece — quatro
regras só estão certas por vencerem outra que também casaria:

  - pet antes de higiene   → CHAMPÚ PERRO GATO é do animal, não do banho dele
  - peixe antes de carne   → LOMO BACALAO tem "LOMO", que é corte de porco
  - suco antes de fruta    → PIÑA S/AZ AÑADIDO é bebida, não abacaxi
  - snack antes de verdura → PATATAS EXTRACRUNCH é batata frita de pacote

Fronteira de palavra (`\\b`) não é zelo: sem ela `DIA` casa `MEDIA MARKT`, que
foi o defeito medido na Fase 10.6 do ledger — e que ficou meses sem ninguém
notar, porque a linha fica categorizada, só que errado.

Medido contra os 2.490 itens reais: **94,8% do gasto** classificado. O que
sobra aparece como `(sem categoria)` no dashboard, nunca escondido — é ele que
vira a fila de correção na aba.
"""

# (prioridade, padrao_regex, categoria, subcategoria, observacao)
REGRAS = [
    # 1-9 — o que tem de vencer tudo.
    (1, r"\bPERRO\b|\bGATO\b|ARENA AGLOMERANTE|\bPIENSO\b|GOURMET MAXI",
     "pet", "",
     "Animal antes de higiene: CHAMPU PERRO GATO cairia em champu. GOURMET MAXI e racao."),
    (2, r"PAÑAL|DODOT|TOALLITA BEBÉ|BASTONCILLOS BEBÉ|CAMBIADOR DESECHABLE|\bBEBÉ\b|\bBEBE\b|PROTECTOR CAMA",
     "bebe", "",
     "Fralda, lenco e higiene da Sofia."),

    # 10-19 — peixe antes de carne.
    (10, r"^PESCADO|SALMÓN|SALMON|\bBACAL|\bSEPIA\b|LANGOSTIN|\bDORADA\b|\bMERLUZA\b|\bATÚN\b|\bATUN\b|GAMBA|\bPULPO\b|\bMEJILLON|\bANCHOA|\bBOQUERON",
     "peixes", "",
     "Peixe e frutos do mar. Vem antes de carnes por causa de LOMO BACALAO."),

    # 20-29 — carnes
    (20, r"EMBUTIDO|ESCALOPIN|ENTRECOT|SOLOMILLO|CONTRAMUSLO|\bMUSLO\b|PECHUGA|\bALAS\b|PANCETA|\bJAMÓN\b|\bJAMON\b|BURGER|HAMBURGUESA|\bLOMO\b|\bAÑOJO\b|\bVACUNO\b|\bCERDO\b|\bPOLLO\b|CHULETA|\bCH\. PALO|RIÑONAD|\bCARNE\b|SALCHICH|CHORIZO|\bBACON\b|RESERVA LONCHAS|S\.JAMON|TERUEL TAPAS|\bPAVO\b|\bTERNERA\b",
     "carnes", "",
     "Corte, ave e embutido."),

    # 30-39 — laticinios; e o suco, que tem de vencer o nome da fruta.
    (30, r"\bQUESO\b|^Q[\. ]|\bQ RALLADO|0% CON FRUTAS|MOZZARELLA|GRANA PADANO|\bFETA\b|MANTEQUILLA|\bNATA\b|\bGRIEGO\b|YOGUR|\bSKYR\b|\bLECHE\b|\bHUEVOS?\b|\+ ?PROT|PROTEÍNAS|\bKEFIR\b|CUAJADA|\bQ\. ?LONCHAS|\bRICOTTA\b|PANNA COTTA|BATIDO PROT|\bMASCARPONE\b|\bBURRATA\b",
     "laticinios-ovos", "",
     "Laticinio, iogurte e ovo. O +PROTEINAS e iogurte proteico, nao suplemento."),
    (35, r"\bZUMO\b|NECTAR|S/AZ AÑADID|\bBATIDO\b|ANTIOX FRUTAS",
     "bebidas", "suco",
     "Suco antes de fruta: PIÑA S/AZ ANADIDO e bebida, nao abacaxi. Sem isto, 'frutas' inflava."),

    # 40-49 — frutas; e o snack, que tem de vencer PATATA.
    (40, r"\bPAPAYA\b|\bBANANA\b|\bMANGO\b|FRAMBUESA|AGUACATE|\bFRESA\b|\bFRESÓN\b|\bFRESON\b|\bMORA\b|ARÁNDANO|ARANDANO|\bKIWI\b|\bPIÑA\b|\bUVA\b|\bLIMON\b|\bLIMÓN\b|NARANJA|\bMANZ|\bSANDÍA\b|\bSANDIA\b|\bMELÓN\b|\bMELON\b|\bPERA\b|MEDJOUL|\bDÁTIL\b|\bDATIL\b|\bCIRUELA\b|\bMANDARIN|\bCOCO\b|MARACUYA|\bAÇAÍ\b|\bACAI\b|\bPITAYA\b|ROJA DULCE|FRUTOS ROJOS|\bTROPICAL\b|\bHIGO\b|\bPARAGUAYO\b|\bNECTARINA\b|\bPOMELO\b",
     "frutas", "",
     "Fruta fresca."),
    (45, r"EXTRACRUNCH|\bCHIPS\b|\bSNACK\b|APERITIVO|\bPATATAS FRITAS",
     "mercearia", "snack",
     "Snack antes de verdura: PATATAS EXTRACRUNCH e batata frita de pacote, nao batata."),

    # 50-59 — verduras e legumes
    (50, r"\bBATATA|BROTES TIERNOS|CHAMPIÑON|BROCOLI|BRÓCOLI|ESPINACA|CEBOLL|\bPATATA|PEREJIL|ALBAHACA|T\.CHERRY|\bTOMATE|CALABAZA|\bYUCA\b|LECHUGA|ZANAHORIA|PIMIENTO|CALABACIN|BERENJENA|\bAJO\b|PEPINO|\bPUERRO|\bJUDÍA|GUACAMOLE|\bSETAS?\b|RÚCULA|\bCANÓNIGO|\bAPIO\b|\bJENGIBRE\b|\bREMOLACHA\b|\bMAIZ DULCE\b|\bGUISANTE",
     "verduras", "",
     "Verdura, legume e erva fresca."),

    # 60-69 — padaria
    (60, r"\bPAN\b|MEDIALUNA|TORTILLA DE MAIZ|\bBOLLO\b|CROISSANT|BAGUET|\bHARINA\b|MAGDALENA|\bTOSTAD|\bPICOS\b|\bCHAPATA\b",
     "padaria", "",
     "Pao e panificado. TORTILLA DE MAIZ e pao; TORTILLA PAT C/CEB e prato pronto."),

    # 70-79 — mercearia
    (70, r"\bARROZ\b|TAGLIATELLE|\bPASTA\b|MACARR|ESPAGUET|SPAGHETTI|\bACEITE\b|\bALUBIA\b|LENTEJA|GARBANZO|\bMIEL\b|COPOS DE AVENA|SEMILLAS|\bNUEZ\b|\bNUECES\b|ALMENDRA|\bCALDO\b|\bSAL\b|\bAZÚCAR\b|\bAZUCAR\b|VINAGRE|\bSALSA\b|K[ÉE]TCHUP|MAYONESA|MOSTAZA|CONSERVA|MERMELADA|CACAO|CHOCOLATE|BOMB[OÓ]N|GALLETA|CEREALES|TORTILLA PAT|PAELLA VALENCIANA|LECHE CONDENSADA|REDUC\.V\.P|SORBETE|\bESPECIA|SAZONADOR|\bPIZZA\b|\bANACARDO|\bPISTACHO|\bAVELLANA|\bORÉGANO|\bCOMINO|\bCURRY\b|\bTOFU\b|\bHUMMUS\b",
     "mercearia", "",
     "Seco, conserva, tempero, doce e prato pronto."),

    # 80-89 — bebidas
    (80, r"\bSPRITE\b|COCA|\bCOLA\b|\bCERVEZA\b|\bVINO\b|LIMONCELLO|COCKTAIL|BEBIDA AVENA|BEBIDA SOJA|\bCAFE\b|\bCAFÉ\b|\bTÉ\b|INFUSIÓN|\bAGUA\b|REFRESCO|TÓNICA|\bGIN\b|\bRON\b|\bVERMUT\b|\bSIDRA\b",
     "bebidas", "",
     "Bebida, com e sem alcool."),

    # 90-95 — limpeza e descartavel da casa
    (90, r"\bDET\b|DETERG|ESPONJA|BOLSAS ZIP|LIMPIAMUEBLE|VARITAS DIF|LAVAVAJILLAS|SUAVIZANTE|SUAVI-|ROLLO COCINA|PAPEL HIGI|PAPEL HUMEDO|ALCOHOL DE LIMPIEZA|TOALLITAS LIMPIAD|LEJÍA|LEJIA|LIMPIACRISTAL|\bBAYETA\b|\bESTROPAJO\b|\bBASURA\b|AMBIENTADOR|QUITAGRASAS|GEL WC|\bGUANTES\b|ESP VERDE|CIERRA FÁCIL|\bFRIEGASUELOS\b",
     "limpeza", "",
     "Limpeza e descartavel da casa."),

    # 96-99 — higiene pessoal
    (96, r"\bDENT\b|DENTÍFRIC|CINTA DENTAL|CEPILLO|DISCOS DESM|GEL LIMPIADOR|GEL HIDRATANTE|\bCHAMPÚ\b|\bCHAMPU\b|GEL DE BAÑO|DESODORANTE|MAQUINILLA|COMPRESA|TAMPÓN|CREMA HIDRAT|PROTECTOR SOLAR|\bJABÓN\b|\bJABON\b|REPAIR & PROTECT|RECAMBIO SENSITIVE|\bACONDICIONADOR\b|\bCOLONIA\b",
     "higiene", "",
     "Higiene pessoal. Vem depois de pet: CHAMPU PERRO GATO e do animal."),
]

# Ordem de exibição do dashboard. Categoria que existe nas regras mas não está
# aqui ainda aparece — cai no fim, em vez de sumir sem aviso.
ORDEM = [
    "frutas", "verduras", "carnes", "peixes", "laticinios-ovos",
    "padaria", "mercearia", "bebidas", "limpeza", "higiene", "bebe", "pet",
]

ROTULOS = {
    "frutas": "Frutas",
    "verduras": "Verduras e legumes",
    "carnes": "Carnes",
    "peixes": "Peixes e frutos do mar",
    "laticinios-ovos": "Laticínios e ovos",
    "padaria": "Padaria",
    "mercearia": "Mercearia",
    "bebidas": "Bebidas",
    "limpeza": "Limpeza",
    "higiene": "Higiene",
    "bebe": "Bebê",
    "pet": "Pet",
    "": "(sem categoria)",
}


def como_linhas() -> list[list]:
    """As regras no formato da aba, cabeçalho incluído."""
    linhas = [["padrao_regex", "categoria", "subcategoria", "prioridade", "observacao"]]
    for prioridade, padrao, categoria, subcategoria, observacao in sorted(REGRAS):
        linhas.append([padrao, categoria, subcategoria, prioridade, observacao])
    return linhas
