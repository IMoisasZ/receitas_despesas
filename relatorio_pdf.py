import io
import os
from datetime import datetime
import numpy as np
import pandas as pd


def _formatar_moeda(valor: float) -> str:
    sinal = "-" if valor < -0.004 else ""
    return f"{sinal}R$ {abs(float(valor)):,.2f}"


def _formatar_moeda_br(valor: float) -> str:
    sinal = "-" if valor < -0.004 else ""
    txt = f"{abs(float(valor)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {txt}"


def _carregar_logo_bytes(logo_path: str | None = None) -> bytes | None:
    candidatos = [
        logo_path,
        "logo.png",
        "logo.jpg",
        "logo.jpeg",
        "assets/logo.png",
        "assets/logo.jpg",
        "images/logo.png",
        "img/logo.png",
    ]
    for path in candidatos:
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    return f.read()
            except Exception:
                continue
    return None


def _gerar_logo_badge_png_bytes() -> bytes:
    import struct
    import zlib

    w, h = 140, 38
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            if x < 10:
                r, g, b, a = 243, 111, 33, 255
            elif y in (0, h - 1) or x == w - 1:
                r, g, b, a = 0, 92, 185, 255
            else:
                r, g, b, a = 11, 59, 96, 255
            raw.extend((r, g, b, a))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _listar_empresas_ordenadas(*dfs: pd.DataFrame | None) -> list[str]:
    """Retorna empresas unicas priorizando INJETAQ primeiro, depois DESTAQ, depois demais."""
    empresas: set[str] = set()
    for df in dfs:
        if df is not None and not df.empty and "empresa" in df.columns:
            vals = df["empresa"].dropna().astype(str).str.strip()
            vals = vals[vals != ""]
            empresas.update(vals.unique().tolist())

    def _ordem(nome: str) -> tuple[int, str]:
        u = nome.upper()
        if "INJETAQ" in u:
            return (0, u)
        if "DESTAQ" in u:
            return (1, u)
        return (2, u)

    return sorted(empresas, key=_ordem)


def _resolver_marca_cabecalho(empresas: list[str], titulo_escopo: str = "") -> str:
    """Define o texto exibido no badge do cabecalho conforme a empresa do relatorio/bloco."""
    if len(empresas) == 1:
        emp_u = empresas[0].upper()
        if "DESTAQ" in emp_u:
            return "DESTAQ"
        if "INJETAQ" in emp_u:
            return "INJETAQ"
        return emp_u[:14]

    if len(empresas) > 1:
        return " | ".join(
            "DESTAQ" if "DESTAQ" in e.upper() else ("INJETAQ" if "INJETAQ" in e.upper() else e.upper()[:10])
            for e in empresas
        )[:18]

    esc_u = str(titulo_escopo).upper()
    if "DESTAQ" in esc_u and "INJETAQ" not in esc_u:
        return "DESTAQ"
    return "INJETAQ"


def calcular_indicadores_financeiros(df_periodo: pd.DataFrame, df_prev: pd.DataFrame | None = None) -> dict:
    if df_periodo.empty:
        return {
            "total_entradas": 0.0,
            "total_saidas": 0.0,
            "saldo_liquido": 0.0,
            "qtd_lancamentos": 0,
            "qtd_meses": 0,
            "media_mensal_entradas": 0.0,
            "media_mensal_saidas": 0.0,
            "resultado_medio_mensal": 0.0,
            "margem_caixa_pct": 0.0,
            "indice_cobertura": 0.0,
            "burn_rate_mensal": 0.0,
            "volatilidade_saldo": 0.0,
            "concentracao_top5_saidas_pct": 0.0,
            "concentracao_top5_entradas_pct": 0.0,
            "ticket_medio_saida": 0.0,
            "ticket_medio_entrada": 0.0,
            "melhor_mes": "-",
            "melhor_mes_valor": 0.0,
            "pior_mes": "-",
            "pior_mes_valor": 0.0,
            "meses_positivos": 0,
            "meses_negativos": 0,
            "peso_custo_direto_pct": 0.0,
            "peso_desp_adm_pct": 0.0,
            "peso_desp_fin_pct": 0.0,
            "prev_entradas": 0.0,
            "prev_saidas": 0.0,
            "prev_saldo": 0.0,
            "prev_meses": 0,
            "prev_media_entradas": 0.0,
            "prev_media_saidas": 0.0,
            "prev_cobertura": 0.0,
        }

    df = df_periodo.copy()
    df["credito"] = pd.to_numeric(df["credito"], errors="coerce").fillna(0.0)
    df["debito"] = pd.to_numeric(df["debito"], errors="coerce").fillna(0.0)
    df["saldo"] = df["credito"] - df["debito"]

    total_entradas = float(df["credito"].sum())
    total_saidas = float(df["debito"].sum())
    saldo_liquido = total_entradas - total_saidas
    qtd_lancamentos = int(len(df))
    qtd_meses = max(int(df["ano_mes"].nunique()), 1)

    media_mensal_entradas = total_entradas / qtd_meses
    media_mensal_saidas = total_saidas / qtd_meses
    resultado_medio_mensal = saldo_liquido / qtd_meses
    margem_caixa_pct = (saldo_liquido / total_entradas * 100.0) if total_entradas > 0 else 0.0
    indice_cobertura = (total_entradas / total_saidas) if total_saidas > 0 else 0.0
    burn_rate_mensal = media_mensal_saidas

    saldos_mensais = df.groupby("ano_mes")["saldo"].sum().sort_index()
    volatilidade_saldo = float(saldos_mensais.std(ddof=0)) if len(saldos_mensais) > 1 else 0.0

    melhor_mes = str(saldos_mensais.idxmax()) if not saldos_mensais.empty else "-"
    melhor_mes_valor = float(saldos_mensais.max()) if not saldos_mensais.empty else 0.0
    pior_mes = str(saldos_mensais.idxmin()) if not saldos_mensais.empty else "-"
    pior_mes_valor = float(saldos_mensais.min()) if not saldos_mensais.empty else 0.0
    meses_positivos = int((saldos_mensais > 0).sum())
    meses_negativos = int((saldos_mensais < 0).sum())

    cat_upper = df["categoria"].astype(str).str.upper() if "categoria" in df.columns else pd.Series("", index=df.index)
    custo_direto = float(df.loc[cat_upper.str.contains("CUSTO"), "debito"].sum())
    desp_adm = float(df.loc[cat_upper.str.contains("ADM"), "debito"].sum())
    desp_fin = float(df.loc[cat_upper.str.contains("FINANC"), "debito"].sum())

    peso_custo_direto_pct = (custo_direto / total_saidas * 100.0) if total_saidas > 0 else 0.0
    peso_desp_adm_pct = (desp_adm / total_saidas * 100.0) if total_saidas > 0 else 0.0
    peso_desp_fin_pct = (desp_fin / total_saidas * 100.0) if total_saidas > 0 else 0.0

    saidas_fav = df[df["debito"] > 0].groupby("favorecido")["debito"].sum().sort_values(ascending=False) if "favorecido" in df.columns else pd.Series(dtype=float)
    entradas_fav = df[df["credito"] > 0].groupby("favorecido")["credito"].sum().sort_values(ascending=False) if "favorecido" in df.columns else pd.Series(dtype=float)

    top5_saidas = float(saidas_fav.head(5).sum()) if not saidas_fav.empty else 0.0
    top5_entradas = float(entradas_fav.head(5).sum()) if not entradas_fav.empty else 0.0

    concentracao_top5_saidas_pct = (top5_saidas / total_saidas * 100.0) if total_saidas > 0 else 0.0
    concentracao_top5_entradas_pct = (top5_entradas / total_entradas * 100.0) if total_entradas > 0 else 0.0

    qtd_saidas = int((df["debito"] > 0).sum())
    qtd_entradas = int((df["credito"] > 0).sum())
    ticket_medio_saida = (total_saidas / qtd_saidas) if qtd_saidas > 0 else 0.0
    ticket_medio_entrada = (total_entradas / qtd_entradas) if qtd_entradas > 0 else 0.0

    prev_entradas = prev_saidas = prev_saldo = prev_media_entradas = prev_media_saidas = prev_cobertura = 0.0
    prev_meses = 0
    if df_prev is not None and not df_prev.empty:
        prev_entradas = float(pd.to_numeric(df_prev.get("credito_previsto", 0.0), errors="coerce").fillna(0.0).sum())
        prev_saidas = float(pd.to_numeric(df_prev.get("debito_previsto", 0.0), errors="coerce").fillna(0.0).sum())
        prev_saldo = float(
            pd.to_numeric(df_prev.get("saldo_previsto", prev_entradas - prev_saidas), errors="coerce")
            .fillna(0.0)
            .sum()
        )
        prev_meses = max(int(df_prev["ano_mes"].nunique()), 1) if "ano_mes" in df_prev.columns else 1
        prev_media_entradas = prev_entradas / prev_meses
        prev_media_saidas = prev_saidas / prev_meses
        prev_cobertura = (prev_entradas / prev_saidas) if prev_saidas > 0 else 0.0

    return {
        "total_entradas": total_entradas,
        "total_saidas": total_saidas,
        "saldo_liquido": saldo_liquido,
        "qtd_lancamentos": qtd_lancamentos,
        "qtd_meses": qtd_meses,
        "media_mensal_entradas": media_mensal_entradas,
        "media_mensal_saidas": media_mensal_saidas,
        "resultado_medio_mensal": resultado_medio_mensal,
        "margem_caixa_pct": margem_caixa_pct,
        "indice_cobertura": indice_cobertura,
        "burn_rate_mensal": burn_rate_mensal,
        "volatilidade_saldo": volatilidade_saldo,
        "concentracao_top5_saidas_pct": concentracao_top5_saidas_pct,
        "concentracao_top5_entradas_pct": concentracao_top5_entradas_pct,
        "ticket_medio_saida": ticket_medio_saida,
        "ticket_medio_entrada": ticket_medio_entrada,
        "melhor_mes": melhor_mes,
        "melhor_mes_valor": melhor_mes_valor,
        "pior_mes": pior_mes,
        "pior_mes_valor": pior_mes_valor,
        "meses_positivos": meses_positivos,
        "meses_negativos": meses_negativos,
        "peso_custo_direto_pct": peso_custo_direto_pct,
        "peso_desp_adm_pct": peso_desp_adm_pct,
        "peso_desp_fin_pct": peso_desp_fin_pct,
        "prev_entradas": prev_entradas,
        "prev_saidas": prev_saidas,
        "prev_saldo": prev_saldo,
        "prev_meses": prev_meses,
        "prev_media_entradas": prev_media_entradas,
        "prev_media_saidas": prev_media_saidas,
        "prev_cobertura": prev_cobertura,
    }


def _escapar_pdf(texto: object) -> str:
    s = "" if texto is None else str(texto)
    s = s.encode("latin-1", errors="replace").decode("latin-1")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _truncar(texto: object, max_chars: int) -> str:
    s = "" if texto is None else str(texto).strip()
    return s if len(s) <= max_chars else s[: max_chars - 1] + "."


def _extrair_png_para_pdf(png_bytes: bytes) -> tuple[int, int, bytes, bytes | None] | None:
    import struct
    import zlib

    if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    w = h = bit_depth = color_type = 0
    idat_chunks = bytearray()
    while pos + 8 <= len(png_bytes):
        length = struct.unpack("!I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        cdata = png_bytes[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type, _, _, _ = struct.unpack("!IIBBBBB", cdata)
        elif ctype == b"IDAT":
            idat_chunks.extend(cdata)
        elif ctype == b"IEND":
            break

    if bit_depth != 8 or color_type not in (2, 6) or w == 0 or h == 0:
        return None

    bpp = 3 if color_type == 2 else 4
    raw = zlib.decompress(bytes(idat_chunks))
    stride = w * bpp
    recon = bytearray(h * stride)

    for y in range(h):
        ftype = raw[y * (stride + 1)]
        row_src = raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)]
        row_dst_off = y * stride
        for x in range(stride):
            val = row_src[x]
            a = recon[row_dst_off + x - bpp] if x >= bpp else 0
            b = recon[row_dst_off - stride + x] if y > 0 else 0
            c = recon[row_dst_off - stride + x - bpp] if (y > 0 and x >= bpp) else 0
            if ftype == 1:
                val = (val + a) & 0xFF
            elif ftype == 2:
                val = (val + b) & 0xFF
            elif ftype == 3:
                val = (val + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                val = (val + pr) & 0xFF
            recon[row_dst_off + x] = val

    rgb = bytearray()
    alpha = bytearray() if color_type == 6 else None
    for i in range(0, len(recon), bpp):
        rgb.extend(recon[i : i + 3])
        if alpha is not None:
            alpha.append(recon[i + 3])

    rgb_comp = zlib.compress(bytes(rgb), level=6)
    alpha_comp = zlib.compress(bytes(alpha), level=6) if alpha is not None else None
    return w, h, rgb_comp, alpha_comp


class _PDFCanvasBuilder:
    def __init__(
        self,
        titulo_escopo: str,
        periodo_label: str,
        logo_png: bytes | None = None,
        titulo_doc: str = "RELATORIO EXECUTIVO FINANCEIRO E INDICADORES",
        marca_cabecalho: str = "INJETAQ",
    ):
        self.page_w = 595.0
        self.page_h = 842.0
        self.margin_l = 34.0
        self.margin_r = 34.0
        self.content_w = self.page_w - self.margin_l - self.margin_r
        self.bottom_limit = 42.0
        self.titulo_escopo = titulo_escopo
        self.periodo_label = periodo_label
        self.titulo_doc = titulo_doc
        self.marca_cabecalho = marca_cabecalho
        self.gerado_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        self.logo_info = _extrair_png_para_pdf(logo_png) if logo_png else None

        self.paginas: list[list[str]] = []
        self.cmds: list[str] = []
        self.y = self.page_h
        self.nova_pagina(primeira=True)

    def _rgb_fill(self, r: float, g: float, b: float):
        self.cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg")

    def _rgb_stroke(self, r: float, g: float, b: float):
        self.cmds.append(f"{r:.3f} {g:.3f} {b:.3f} RG")

    def rect(self, x: float, y_top: float, w: float, h: float, fill_rgb=None, stroke_rgb=None, line_w: float = 0.6):
        y_bot = y_top - h
        self.cmds.append(f"{line_w:.2f} w")
        if fill_rgb is not None:
            self._rgb_fill(*fill_rgb)
        if stroke_rgb is not None:
            self._rgb_stroke(*stroke_rgb)
        op = "B" if (fill_rgb and stroke_rgb) else ("f" if fill_rgb else "S")
        self.cmds.append(f"{x:.2f} {y_bot:.2f} {w:.2f} {h:.2f} re {op}")

    def texto(self, x: float, y_base: float, txt: str, size: float = 9.0, bold: bool = False, rgb=(0.12, 0.16, 0.22)):
        self._rgb_fill(*rgb)
        font = "/F2" if bold else "/F1"
        esc = _escapar_pdf(txt)
        self.cmds.append(f"BT {font} {size:.1f} Tf 1 0 0 1 {x:.2f} {y_base:.2f} Tm ({esc}) Tj ET")

    def texto_direita(self, x_right: float, y_base: float, txt: str, size: float = 9.0, bold: bool = False, rgb=(0.12, 0.16, 0.22)):
        est_w = len(str(txt)) * size * 0.51
        self.texto(max(self.margin_l, x_right - est_w), y_base, txt, size=size, bold=bold, rgb=rgb)

    def nova_pagina(self, primeira: bool = False):
        if self.cmds:
            self.paginas.append(self.cmds)
        self.cmds = []

        header_h = 64.0 if primeira else 42.0
        self.rect(0, self.page_h, self.page_w, header_h, fill_rgb=(0.043, 0.231, 0.376))
        self.rect(0, self.page_h - header_h, self.page_w, 3.0, fill_rgb=(0.953, 0.435, 0.129))

        title_max_w = (self.content_w - 138.0) if self.logo_info is not None else self.content_w
        if self.logo_info is not None:
            lw, lh, _, _ = self.logo_info
            disp_h = 24.0 if primeira else 18.0
            disp_w = min(120.0, disp_h * (lw / max(lh, 1)))
            lx = self.page_w - self.margin_r - disp_w
            ly = self.page_h - (header_h + disp_h) / 2.0
            self.cmds.append(f"q {disp_w:.2f} 0 0 {disp_h:.2f} {lx:.2f} {ly:.2f} cm /Im1 Do Q")
            if lw == 140 and lh == 38:
                fsize = 9.0 if primeira else 7.4
                if len(self.marca_cabecalho) > 10:
                    fsize = 7.2 if primeira else 6.2
                self.texto(
                    lx + 12,
                    ly + (disp_h * 0.32),
                    _truncar(self.marca_cabecalho, 18),
                    size=fsize,
                    bold=True,
                    rgb=(1, 1, 1),
                )

        if primeira:
            titulo_ajustado = self._ajustar_linha_largura(self.titulo_doc, title_max_w, size=12.0, bold=True)
            self.texto(
                self.margin_l,
                self.page_h - 26,
                titulo_ajustado,
                size=12.0,
                bold=True,
                rgb=(1.0, 1.0, 1.0),
            )
            sub_raw = f"Escopo: {self.titulo_escopo} | Periodo: {self.periodo_label} | Emissao: {self.gerado_em}"
            sub_size = 7.8
            sub_ajustado = self._ajustar_linha_largura(sub_raw, title_max_w, size=sub_size, bold=False)
            self.texto(
                self.margin_l,
                self.page_h - 45,
                sub_ajustado,
                size=sub_size,
                bold=False,
                rgb=(0.86, 0.92, 0.98),
            )
        else:
            hdr_raw = f"{self.titulo_doc}  |  {self.titulo_escopo} ({self.periodo_label})"
            hdr_ajustado = self._ajustar_linha_largura(hdr_raw, title_max_w, size=8.2, bold=True)
            self.texto(
                self.margin_l,
                self.page_h - 25,
                hdr_ajustado,
                size=8.2,
                bold=True,
                rgb=(1.0, 1.0, 1.0),
            )

        self.y = self.page_h - header_h - 18.0

    def iniciar_parte(
        self,
        titulo_parte: str,
        subtitulo_parte: str = "",
        escopo_parte: str | None = None,
        marca_parte: str | None = None,
        primeira_pagina_parte: bool = False,
    ):
        """Inicia uma nova parte no PDF unico atualizando escopo e marca (ex.: INJETAQ / DESTAQ) no cabecalho."""
        if escopo_parte is not None:
            self.titulo_escopo = escopo_parte
        if marca_parte is not None:
            self.marca_cabecalho = marca_parte

        if not primeira_pagina_parte:
            self.nova_pagina(primeira=False)

        banner_h = 34.0 if subtitulo_parte else 24.0
        self.rect(self.margin_l, self.y, self.content_w, banner_h, fill_rgb=(0.935, 0.960, 0.988), stroke_rgb=(0.043, 0.231, 0.376), line_w=0.8)
        self.rect(self.margin_l, self.y, 5.0, banner_h, fill_rgb=(0.043, 0.231, 0.376))
        self.texto(self.margin_l + 12.0, self.y - 15.0, _truncar(titulo_parte, 85), size=10.2, bold=True, rgb=(0.043, 0.231, 0.376))
        if subtitulo_parte:
            self.texto(self.margin_l + 12.0, self.y - 27.0, _truncar(subtitulo_parte, 95), size=7.8, bold=False, rgb=(0.30, 0.36, 0.44))
        self.y -= (banner_h + 10.0)

    def garantir_espaco(self, altura_necessaria: float):
        if self.y - altura_necessaria < self.bottom_limit:
            self.nova_pagina(primeira=False)

    def secao(self, titulo: str):
        self.garantir_espaco(28.0)
        self.y -= 6.0
        self.rect(self.margin_l, self.y, 4.0, 14.0, fill_rgb=(0.953, 0.435, 0.129))
        self.texto(self.margin_l + 10.0, self.y - 11.0, titulo, size=10.8, bold=True, rgb=(0.043, 0.231, 0.376))
        self.y -= 18.0
        self.rect(self.margin_l, self.y, self.content_w, 0.7, fill_rgb=(0.82, 0.85, 0.90))
        self.y -= 8.0

    def subtitulo_grafico(self, titulo: str):
        self.garantir_espaco(18.0)
        self.texto(self.margin_l, self.y - 10.0, titulo, size=8.4, bold=True, rgb=(0.25, 0.30, 0.38))
        self.y -= 15.0

    def grade_kpis(self, cards: list[tuple[str, str, str, tuple[float, float, float]]]):
        cols = len(cards)
        gap = 8.0
        card_w = (self.content_w - gap * (cols - 1)) / cols
        card_h = 52.0
        self.garantir_espaco(card_h + 8.0)

        for idx, (titulo, valor, subtitulo, cor_val) in enumerate(cards):
            cx = self.margin_l + idx * (card_w + gap)
            self.rect(cx, self.y, card_w, card_h, fill_rgb=(0.972, 0.980, 0.992), stroke_rgb=(0.82, 0.86, 0.92), line_w=0.6)
            self.rect(cx, self.y, card_w, 2.5, fill_rgb=cor_val)
            self.texto(cx + 7.0, self.y - 14.0, _truncar(titulo.upper(), 28), size=6.8, bold=True, rgb=(0.40, 0.45, 0.52))
            self.texto(cx + 7.0, self.y - 31.0, _truncar(valor, 22), size=10.2, bold=True, rgb=cor_val)
            self.texto(cx + 7.0, self.y - 44.0, _truncar(subtitulo, 32), size=6.8, bold=False, rgb=(0.45, 0.50, 0.56))

        self.y -= (card_h + 8.0)

    def tabela(
        self,
        colunas: list[tuple[str, float, str]],
        linhas: list[list[tuple[str, tuple[float, float, float] | None]]],
        row_h: float = 16.5,
    ):
        soma_pesos = sum(c[1] for c in colunas)
        larguras = [self.content_w * (c[1] / soma_pesos) for c in colunas]
        header_h = 19.0

        def _desenhar_cabecalho():
            self.rect(self.margin_l, self.y, self.content_w, header_h, fill_rgb=(0.043, 0.231, 0.376))
            x_cur = self.margin_l
            for (nome, _, align), w_col in zip(colunas, larguras):
                if align == "R":
                    self.texto_direita(x_cur + w_col - 5.0, self.y - 13.0, nome, size=7.8, bold=True, rgb=(1, 1, 1))
                else:
                    self.texto(x_cur + 5.0, self.y - 13.0, nome, size=7.8, bold=True, rgb=(1, 1, 1))
                x_cur += w_col
            self.y -= header_h

        self.garantir_espaco(header_h + row_h * min(len(linhas), 3) + 6.0)
        _desenhar_cabecalho()

        for r_idx, row in enumerate(linhas):
            if self.y - row_h < self.bottom_limit:
                self.nova_pagina(primeira=False)
                _desenhar_cabecalho()

            bg = (0.975, 0.982, 0.990) if r_idx % 2 == 1 else (1.0, 1.0, 1.0)
            self.rect(self.margin_l, self.y, self.content_w, row_h, fill_rgb=bg, stroke_rgb=(0.88, 0.90, 0.93), line_w=0.4)

            x_cur = self.margin_l
            for (_, _, align), w_col, (val_str, cor_txt) in zip(colunas, larguras, row):
                cor_final = cor_txt if cor_txt is not None else (0.14, 0.18, 0.24)
                max_c = max(6, int(w_col / 4.3))
                txt_limpo = _truncar(val_str, max_c)
                if align == "R":
                    self.texto_direita(x_cur + w_col - 5.0, self.y - 11.5, txt_limpo, size=7.6, bold=(cor_txt is not None), rgb=cor_final)
                else:
                    self.texto(x_cur + 5.0, self.y - 11.5, txt_limpo, size=7.6, bold=False, rgb=cor_final)
                x_cur += w_col
            self.y -= row_h

        self.y -= 8.0

    def grafico_barras_horizontais(self, itens: list[tuple[str, float]], cor_barra=(0.953, 0.435, 0.129)):
        if not itens:
            return
        max_val = max(abs(v) for _, v in itens) or 1.0
        row_h = 16.0
        self.garantir_espaco(len(itens) * row_h + 10.0)

        label_w = 195.0
        val_w = 95.0
        bar_max_w = self.content_w - label_w - val_w - 10.0

        for label, val in itens:
            self.texto(self.margin_l, self.y - 11.0, _truncar(label, 38), size=7.6, bold=False, rgb=(0.18, 0.22, 0.28))
            bx = self.margin_l + label_w
            self.rect(bx, self.y - 3.0, bar_max_w, 9.0, fill_rgb=(0.92, 0.94, 0.97))
            bw = max(2.0, bar_max_w * (abs(val) / max_val))
            self.rect(bx, self.y - 3.0, bw, 9.0, fill_rgb=cor_barra)
            self.texto_direita(
                self.margin_l + self.content_w,
                self.y - 11.0,
                _formatar_moeda_br(val),
                size=7.6,
                bold=True,
                rgb=cor_barra,
            )
            self.y -= row_h
        self.y -= 6.0

    def compilar_pdf(self) -> bytes:
        if self.cmds:
            self.paginas.append(self.cmds)
            self.cmds = []

        total_pags = len(self.paginas)
        for idx, p_cmds in enumerate(self.paginas, start=1):
            p_cmds.append("0.780 0.820 0.870 RG 0.6 w")
            p_cmds.append(f"{self.margin_l:.2f} 32.00 m {self.page_w - self.margin_r:.2f} 32.00 l S")
            rodape = f"Documento Gerencial Confidencial  |  Pagina {idx} de {total_pags}"
            esc = _escapar_pdf(rodape)
            p_cmds.append(f"0.450 0.500 0.560 rg BT /F1 7.5 Tf 1 0 0 1 {self.margin_l:.2f} 20.00 Tm ({esc}) Tj ET")

        objetos: dict[int, bytes] = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        }

        next_id = 5
        xobject_dict_str = ""
        if self.logo_info is not None:
            lw, lh, rgb_comp, alpha_comp = self.logo_info
            img_id = next_id
            next_id += 1
            smask_str = ""
            if alpha_comp is not None:
                smask_id = next_id
                next_id += 1
                objetos[smask_id] = (
                    f"<< /Type /XObject /Subtype /Image /Width {lw} /Height {lh} "
                    f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
                    f"/Length {len(alpha_comp)} >>\nstream\n".encode("ascii")
                    + alpha_comp
                    + b"\nendstream"
                )
                smask_str = f" /SMask {smask_id} 0 R"

            objetos[img_id] = (
                f"<< /Type /XObject /Subtype /Image /Width {lw} /Height {lh} "
                f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode{smask_str} "
                f"/Length {len(rgb_comp)} >>\nstream\n".encode("ascii")
                + rgb_comp
                + b"\nendstream"
            )
            xobject_dict_str = f" /XObject << /Im1 {img_id} 0 R >>"

        page_ids: list[int] = []
        for p_cmds in self.paginas:
            p_id = next_id
            c_id = next_id + 1
            next_id += 2
            page_ids.append(p_id)

            stream_bytes = "\n".join(p_cmds).encode("latin-1", errors="replace")
            objetos[p_id] = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.page_w:.0f} {self.page_h:.0f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >>{xobject_dict_str} >> "
                f"/Contents {c_id} 0 R >>"
            ).encode("ascii")
            objetos[c_id] = (
                f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
                + stream_bytes
                + b"\nendstream"
            )

        objetos[2] = (
            f"<< /Type /Pages /Kids [{' '.join(f'{pid} 0 R' for pid in page_ids)}] /Count {len(page_ids)} >>"
        ).encode("ascii")

        max_obj = max(objetos.keys())
        out = io.BytesIO()
        out.write(b"%PDF-1.4\n")
        offsets: dict[int, int] = {}

        for obj_id in range(1, max_obj + 1):
            offsets[obj_id] = out.tell()
            out.write(f"{obj_id} 0 obj\n".encode("ascii"))
            out.write(objetos[obj_id])
            out.write(b"\nendobj\n")

        xref_pos = out.tell()
        out.write(f"xref\n0 {max_obj + 1}\n".encode("ascii"))
        out.write(b"0000000000 65535 f \n")
        for obj_id in range(1, max_obj + 1):
            out.write(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

        out.write(
            f"trailer\n<< /Size {max_obj + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        )
        return out.getvalue()

    def _estimar_largura_texto(self, txt: str, size: float, bold: bool = False) -> float:
        # Largura média conservadora em Helvetica / Helvetica-Bold para WinAnsiEncoding
        fator = 0.50 if bold else 0.47
        return len(str(txt)) * size * fator

    def _ajustar_linha_largura(self, txt: str, max_w: float, size: float, bold: bool = False) -> str:
        s = "" if txt is None else str(txt).strip()
        if max_w <= 20 or not s:
            return s
        if self._estimar_largura_texto(s, size, bold) <= max_w:
            return s
        # Tenta compactar rótulos longos antes de truncar com ponto
        compacto = (
            s.replace(" | Emissao: ", " | ")
            .replace("Periodo: ", "")
            .replace("Efetivado + Previsto", "Real+Prev")
            .replace("Prev (", "Prev. (")
        )
        if self._estimar_largura_texto(compacto, size, bold) <= max_w:
            return compacto

        alvo = compacto
        while len(alvo) > 1 and self._estimar_largura_texto(alvo + ".", size, bold) > max_w:
            alvo = alvo[:-1]
        return (alvo + ".") if alvo else ""


def _renderizar_corpo_executivo(
    pdf: _PDFCanvasBuilder,
    df_periodo: pd.DataFrame,
    indicadores: dict,
    df_prev: pd.DataFrame | None = None,
    incluir_tabela_empresas: bool = True,
):
    azul = (0.0, 0.361, 0.725)
    laranja = (0.851, 0.373, 0.008)
    verde = (0.086, 0.502, 0.239)
    neutro = (0.14, 0.18, 0.24)
    cor_saldo = verde if indicadores["saldo_liquido"] >= 0 else laranja

    pdf.secao("1. PAINEL EXECUTIVO DE INDICADORES E METRICAS")

    pdf.grade_kpis([
        ("Total Entradas (Creditos)", _formatar_moeda_br(indicadores["total_entradas"]), f"{indicadores['qtd_meses']} meses analisados", azul),
        ("Total Saidas (Debitos)", _formatar_moeda_br(indicadores["total_saidas"]), f"{indicadores['qtd_lancamentos']} lancamentos", laranja),
        ("Saldo Liquido Periodo", _formatar_moeda_br(indicadores["saldo_liquido"]), f"Margem: {indicadores['margem_caixa_pct']:.1f}%", cor_saldo),
        ("Indice de Cobertura", f"{indicadores['indice_cobertura']:.2f}x", "Entradas / Saidas (>1.00x ideal)", verde if indicadores["indice_cobertura"] >= 1.0 else laranja),
    ])

    pdf.grade_kpis([
        ("Media Mensal Entradas", _formatar_moeda_br(indicadores["media_mensal_entradas"]), "Receita media por mes", azul),
        ("Burn Rate Mensal (Saidas)", _formatar_moeda_br(indicadores["burn_rate_mensal"]), "Desembolso medio mensal", laranja),
        ("Resultado Medio Mensal", _formatar_moeda_br(indicadores["resultado_medio_mensal"]), f"{indicadores['meses_positivos']}m pos / {indicadores['meses_negativos']}m neg", cor_saldo),
        ("Volatilidade Saldo Mensal", _formatar_moeda_br(indicadores["volatilidade_saldo"]), "Desvio padrao mensal", neutro),
    ])

    pdf.grade_kpis([
        ("Melhor Mes (Saldo)", indicadores["melhor_mes"], _formatar_moeda_br(indicadores["melhor_mes_valor"]), verde),
        ("Pior Mes (Saldo)", indicadores["pior_mes"], _formatar_moeda_br(indicadores["pior_mes_valor"]), laranja),
        ("Concentracao Top 5 Saidas", f"{indicadores['concentracao_top5_saidas_pct']:.1f}%", f"Ticket medio: {_formatar_moeda_br(indicadores['ticket_medio_saida'])}", laranja),
        ("Concentracao Top 5 Entradas", f"{indicadores['concentracao_top5_entradas_pct']:.1f}%", f"Ticket medio: {_formatar_moeda_br(indicadores['ticket_medio_entrada'])}", azul),
    ])

    df = df_periodo.copy() if df_periodo is not None else pd.DataFrame()
    num_sec = 2
    if not df.empty:
        df["credito"] = pd.to_numeric(df.get("credito", 0.0), errors="coerce").fillna(0.0)
        df["debito"] = pd.to_numeric(df.get("debito", 0.0), errors="coerce").fillna(0.0)
        df["saldo"] = df["credito"] - df["debito"]

        pdf.secao(f"{num_sec}. EVOLUCAO MENSAL DO FLUXO DE CAIXA")
        num_sec += 1
        mensal = (
            df.groupby("ano_mes", as_index=False)
            .agg(lancamentos=("saldo", "count"), entradas=("credito", "sum"), saidas=("debito", "sum"), saldo=("saldo", "sum"))
            .sort_values("ano_mes")
        )
        mensal["cobertura"] = np.where(mensal["saidas"] > 0, mensal["entradas"] / mensal["saidas"], 0.0)
        mensal["saldo_acum"] = mensal["saldo"].cumsum()

        linhas_mensal = []
        for _, r in mensal.iterrows():
            c_s = verde if r["saldo"] >= 0 else laranja
            c_ac = verde if r["saldo_acum"] >= 0 else laranja
            linhas_mensal.append([
                (str(r["ano_mes"]), None),
                (str(int(r["lancamentos"])), None),
                (_formatar_moeda_br(r["entradas"]), azul),
                (_formatar_moeda_br(r["saidas"]), laranja),
                (_formatar_moeda_br(r["saldo"]), c_s),
                (_formatar_moeda_br(r["saldo_acum"]), c_ac),
                (f"{r['cobertura']:.2f}x", None),
            ])

        pdf.tabela(
            colunas=[
                ("Ano/Mes", 1.1, "L"),
                ("Lanc.", 0.8, "R"),
                ("Entradas", 1.7, "R"),
                ("Saidas", 1.7, "R"),
                ("Saldo Mes", 1.7, "R"),
                ("Saldo Acum.", 1.7, "R"),
                ("Cobert.", 0.9, "R"),
            ],
            linhas=linhas_mensal,
        )

        if incluir_tabela_empresas and "empresa" in df.columns:
            pdf.secao(f"{num_sec}. DESEMPENHO POR EMPRESA")
            num_sec += 1
            emp_grp = (
                df.groupby("empresa", as_index=False)
                .agg(lancamentos=("saldo", "count"), entradas=("credito", "sum"), saidas=("debito", "sum"), saldo=("saldo", "sum"))
            )
            emp_grp["margem"] = np.where(emp_grp["entradas"] > 0, emp_grp["saldo"] / emp_grp["entradas"] * 100.0, 0.0)
            linhas_emp = []
            for _, r in emp_grp.iterrows():
                c_s = verde if r["saldo"] >= 0 else laranja
                linhas_emp.append([
                    (str(r["empresa"]), None),
                    (str(int(r["lancamentos"])), None),
                    (_formatar_moeda_br(r["entradas"]), azul),
                    (_formatar_moeda_br(r["saidas"]), laranja),
                    (_formatar_moeda_br(r["saldo"]), c_s),
                    (f"{r['margem']:.1f}%", c_s),
                ])
            pdf.tabela(
                colunas=[
                    ("Empresa", 2.2, "L"),
                    ("Lanc.", 0.8, "R"),
                    ("Entradas", 1.8, "R"),
                    ("Saidas", 1.8, "R"),
                    ("Saldo Liquido", 1.8, "R"),
                    ("Margem", 1.0, "R"),
                ],
                linhas=linhas_emp,
            )

        if "categoria" in df.columns:
            pdf.secao(f"{num_sec}. CONSOLIDADO POR CATEGORIA (ENTRADAS E SAIDAS)")
            num_sec += 1
            cat_grp = (
                df.groupby("categoria", as_index=False)
                .agg(entradas=("credito", "sum"), saidas=("debito", "sum"), saldo=("saldo", "sum"))
            )
            cat_grp["part_sai"] = np.where(indicadores["total_saidas"] > 0, cat_grp["saidas"] / indicadores["total_saidas"] * 100.0, 0.0)
            cat_grp["part_ent"] = np.where(indicadores["total_entradas"] > 0, cat_grp["entradas"] / indicadores["total_entradas"] * 100.0, 0.0)
            cat_grp = cat_grp.sort_values(["saidas", "entradas"], ascending=False)

            linhas_cat = []
            for _, r in cat_grp.iterrows():
                c_s = azul if r["saldo"] > 0 else laranja
                linhas_cat.append([
                    (str(r["categoria"]), None),
                    (_formatar_moeda_br(r["entradas"]), azul if r["entradas"] > 0 else None),
                    (_formatar_moeda_br(r["saidas"]), laranja if r["saidas"] > 0 else None),
                    (_formatar_moeda_br(r["saldo"]), c_s),
                    (f"{r['part_sai']:.1f}%", None),
                    (f"{r['part_ent']:.1f}%", None),
                ])
            pdf.tabela(
                colunas=[
                    ("Categoria", 2.6, "L"),
                    ("Entradas", 1.7, "R"),
                    ("Saidas", 1.7, "R"),
                    ("Saldo Liquido", 1.7, "R"),
                    ("% Sai", 0.8, "R"),
                    ("% Ent", 0.8, "R"),
                ],
                linhas=linhas_cat,
            )

            top_cat_sai = cat_grp[cat_grp["saidas"] > 0].head(7)
            if not top_cat_sai.empty:
                pdf.subtitulo_grafico("Saidas por Categoria (Debitos)")
                pdf.grafico_barras_horizontais(
                    [(str(r["categoria"]), float(r["saidas"])) for _, r in top_cat_sai.iterrows()],
                    cor_barra=laranja,
                )

            top_cat_ent = cat_grp[cat_grp["entradas"] > 0].sort_values("entradas", ascending=False).head(7)
            if not top_cat_ent.empty:
                pdf.subtitulo_grafico("Entradas por Categoria (Creditos)")
                pdf.grafico_barras_horizontais(
                    [(str(r["categoria"]), float(r["entradas"])) for _, r in top_cat_ent.iterrows()],
                    cor_barra=azul,
                )

        if "favorecido" in df.columns:
            pdf.secao(f"{num_sec}. TOP 10 FORNECEDORES (SAIDAS) E TOP 10 CLIENTES (ENTRADAS)")
            num_sec += 1
            top_deb = df[df["debito"] > 0].groupby("favorecido")["debito"].sum().sort_values(ascending=False).head(10)
            linhas_deb = [
                [
                    (str(fav), None),
                    (_formatar_moeda_br(val), laranja),
                    (f"{(val / indicadores['total_saidas'] * 100.0) if indicadores['total_saidas'] > 0 else 0.0:.1f}%", None),
                ]
                for fav, val in top_deb.items()
            ]
            if linhas_deb:
                pdf.tabela(
                    colunas=[("Fornecedor / Favorecido (Saidas)", 3.8, "L"), ("Total Debito", 1.8, "R"), ("% Saidas", 1.0, "R")],
                    linhas=linhas_deb,
                )

            top_cred = df[df["credito"] > 0].groupby("favorecido")["credito"].sum().sort_values(ascending=False).head(10)
            linhas_cred = [
                [
                    (str(fav), None),
                    (_formatar_moeda_br(val), azul),
                    (f"{(val / indicadores['total_entradas'] * 100.0) if indicadores['total_entradas'] > 0 else 0.0:.1f}%", None),
                ]
                for fav, val in top_cred.items()
            ]
            if linhas_cred:
                pdf.tabela(
                    colunas=[("Cliente / Favorecido (Entradas)", 3.8, "L"), ("Total Credito", 1.8, "R"), ("% Entradas", 1.0, "R")],
                    linhas=linhas_cred,
                )

    if df_prev is not None and not df_prev.empty:
        pdf.secao(f"{num_sec}. PROJECAO / PREVISAO FINANCEIRA")
        dp = df_prev.copy()
        dp["credito_previsto"] = pd.to_numeric(dp.get("credito_previsto", 0.0), errors="coerce").fillna(0.0)
        dp["debito_previsto"] = pd.to_numeric(dp.get("debito_previsto", 0.0), errors="coerce").fillna(0.0)
        dp["saldo_previsto"] = pd.to_numeric(
            dp.get("saldo_previsto", dp["credito_previsto"] - dp["debito_previsto"]), errors="coerce"
        ).fillna(0.0)

        cor_p = verde if indicadores["prev_saldo"] >= 0 else laranja
        pdf.grade_kpis([
            ("Entradas Previstas", _formatar_moeda_br(indicadores["prev_entradas"]), f"Media: {_formatar_moeda_br(indicadores['prev_media_entradas'])}/mes", azul),
            ("Saidas Previstas", _formatar_moeda_br(indicadores["prev_saidas"]), f"Media: {_formatar_moeda_br(indicadores['prev_media_saidas'])}/mes", laranja),
            ("Saldo Liquido Previsto", _formatar_moeda_br(indicadores["prev_saldo"]), f"{indicadores['prev_meses']} meses projetados", cor_p),
            ("Cobertura Prevista", f"{indicadores['prev_cobertura']:.2f}x", "Entradas / Saidas previstas", verde if indicadores["prev_cobertura"] >= 1.0 else laranja),
        ])

        if "ano_mes" in dp.columns:
            prev_mensal = (
                dp.groupby("ano_mes", as_index=False)[["credito_previsto", "debito_previsto", "saldo_previsto"]]
                .sum()
                .sort_values("ano_mes")
            )
            prev_mensal["saldo_acum"] = prev_mensal["saldo_previsto"].cumsum()
            linhas_pm = []
            for _, r in prev_mensal.iterrows():
                cs = verde if r["saldo_previsto"] >= 0 else laranja
                ca = verde if r["saldo_acum"] >= 0 else laranja
                linhas_pm.append([
                    (str(r["ano_mes"]), None),
                    (_formatar_moeda_br(r["credito_previsto"]), azul),
                    (_formatar_moeda_br(r["debito_previsto"]), laranja),
                    (_formatar_moeda_br(r["saldo_previsto"]), cs),
                    (_formatar_moeda_br(r["saldo_acum"]), ca),
                ])
            pdf.tabela(
                colunas=[
                    ("Mes Previsto", 1.3, "L"),
                    ("Entradas Prev.", 1.8, "R"),
                    ("Saidas Prev.", 1.8, "R"),
                    ("Saldo Prev.", 1.8, "R"),
                    ("Saldo Acum.", 1.8, "R"),
                ],
                linhas=linhas_pm,
            )

        if "categoria" in dp.columns:
            prev_cat = (
                dp.groupby("categoria", as_index=False)[["credito_previsto", "debito_previsto", "saldo_previsto"]]
                .sum()
                .sort_values(["debito_previsto", "credito_previsto"], ascending=False)
            )
            linhas_pc = []
            for _, r in prev_cat.iterrows():
                cs = azul if r["saldo_previsto"] > 0 else laranja
                linhas_pc.append([
                    (str(r["categoria"]), None),
                    (_formatar_moeda_br(r["credito_previsto"]), azul if r["credito_previsto"] > 0 else None),
                    (_formatar_moeda_br(r["debito_previsto"]), laranja if r["debito_previsto"] > 0 else None),
                    (_formatar_moeda_br(r["saldo_previsto"]), cs),
                ])
            pdf.tabela(
                colunas=[
                    ("Categoria Prevista", 3.0, "L"),
                    ("Entradas Prev.", 1.8, "R"),
                    ("Saidas Prev.", 1.8, "R"),
                    ("Saldo Prev.", 1.8, "R"),
                ],
                linhas=linhas_pc,
            )


def _renderizar_corpo_previsao(
    pdf: _PDFCanvasBuilder,
    dp: pd.DataFrame,
    indicadores: dict,
    incluir_tabela_empresas: bool = True,
):
    azul = (0.0, 0.361, 0.725)
    laranja = (0.851, 0.373, 0.008)
    verde = (0.086, 0.502, 0.239)
    neutro = (0.14, 0.18, 0.24)
    cor_saldo = verde if indicadores["saldo_liquido"] >= 0 else laranja

    pdf.secao("1. PAINEL EXECUTIVO DE INDICADORES PREVISTOS")

    pdf.grade_kpis([
        ("Total Entradas Previstas", _formatar_moeda_br(indicadores["total_entradas"]), f"{indicadores['qtd_meses']} meses projetados", azul),
        ("Total Saidas Previstas", _formatar_moeda_br(indicadores["total_saidas"]), f"{indicadores['qtd_lancamentos']} linhas projetadas", laranja),
        ("Saldo Liquido Previsto", _formatar_moeda_br(indicadores["saldo_liquido"]), f"Margem: {indicadores['margem_caixa_pct']:.1f}%", cor_saldo),
        ("Indice de Cobertura Prev.", f"{indicadores['indice_cobertura']:.2f}x", "Entradas / Saidas (>1.00x ideal)", verde if indicadores["indice_cobertura"] >= 1.0 else laranja),
    ])

    pdf.grade_kpis([
        ("Media Mensal Entradas", _formatar_moeda_br(indicadores["media_mensal_entradas"]), "Receita media projetada", azul),
        ("Burn Rate Mensal (Saidas)", _formatar_moeda_br(indicadores["burn_rate_mensal"]), "Desembolso medio projetado", laranja),
        ("Resultado Medio Mensal", _formatar_moeda_br(indicadores["resultado_medio_mensal"]), f"{indicadores['meses_positivos']}m pos / {indicadores['meses_negativos']}m neg", cor_saldo),
        ("Volatilidade Saldo Mensal", _formatar_moeda_br(indicadores["volatilidade_saldo"]), "Desvio padrao projetado", neutro),
    ])

    pdf.grade_kpis([
        ("Melhor Mes Previsto", indicadores["melhor_mes"], _formatar_moeda_br(indicadores["melhor_mes_valor"]), verde),
        ("Pior Mes Previsto", indicadores["pior_mes"], _formatar_moeda_br(indicadores["pior_mes_valor"]), laranja),
        ("Top 5 Subcategorias Saida", f"{indicadores['concentracao_top5_saidas_pct']:.1f}%", f"Media linha: {_formatar_moeda_br(indicadores['ticket_medio_saida'])}", laranja),
        ("Top 5 Subcategorias Entr.", f"{indicadores['concentracao_top5_entradas_pct']:.1f}%", f"Media linha: {_formatar_moeda_br(indicadores['ticket_medio_entrada'])}", azul),
    ])

    if "ano_mes" in dp.columns:
        pdf.secao("2. EVOLUCAO MENSAL DO FLUXO DE CAIXA PREVISTO")
        mensal = (
            dp.groupby("ano_mes", as_index=False)
            .agg(
                linhas=("saldo_previsto", "count"),
                entradas=("credito_previsto", "sum"),
                saidas=("debito_previsto", "sum"),
                saldo=("saldo_previsto", "sum"),
            )
            .sort_values("ano_mes")
        )
        mensal["cobertura"] = np.where(mensal["saidas"] > 0, mensal["entradas"] / mensal["saidas"], 0.0)
        mensal["saldo_acum"] = mensal["saldo"].cumsum()

        linhas_mensal = []
        for _, r in mensal.iterrows():
            c_s = verde if r["saldo"] >= 0 else laranja
            c_ac = verde if r["saldo_acum"] >= 0 else laranja
            linhas_mensal.append([
                (str(r["ano_mes"]), None),
                (str(int(r["linhas"])), None),
                (_formatar_moeda_br(r["entradas"]), azul),
                (_formatar_moeda_br(r["saidas"]), laranja),
                (_formatar_moeda_br(r["saldo"]), c_s),
                (_formatar_moeda_br(r["saldo_acum"]), c_ac),
                (f"{r['cobertura']:.2f}x", None),
            ])

        pdf.tabela(
            colunas=[
                ("Ano/Mes", 1.1, "L"),
                ("Itens", 0.8, "R"),
                ("Entradas Prev.", 1.7, "R"),
                ("Saidas Prev.", 1.7, "R"),
                ("Saldo Mes", 1.7, "R"),
                ("Saldo Acum.", 1.7, "R"),
                ("Cobert.", 0.9, "R"),
            ],
            linhas=linhas_mensal,
        )

    if incluir_tabela_empresas and "empresa" in dp.columns:
        pdf.secao("3. DESEMPENHO PREVISTO POR EMPRESA")
        emp_grp = (
            dp.groupby("empresa", as_index=False)
            .agg(
                linhas=("saldo_previsto", "count"),
                entradas=("credito_previsto", "sum"),
                saidas=("debito_previsto", "sum"),
                saldo=("saldo_previsto", "sum"),
            )
        )
        emp_grp["margem"] = np.where(emp_grp["entradas"] > 0, emp_grp["saldo"] / emp_grp["entradas"] * 100.0, 0.0)
        linhas_emp = []
        for _, r in emp_grp.iterrows():
            c_s = verde if r["saldo"] >= 0 else laranja
            linhas_emp.append([
                (str(r["empresa"]), None),
                (str(int(r["linhas"])), None),
                (_formatar_moeda_br(r["entradas"]), azul),
                (_formatar_moeda_br(r["saidas"]), laranja),
                (_formatar_moeda_br(r["saldo"]), c_s),
                (f"{r['margem']:.1f}%", c_s),
            ])
        pdf.tabela(
            colunas=[
                ("Empresa", 2.2, "L"),
                ("Itens", 0.8, "R"),
                ("Entradas Prev.", 1.8, "R"),
                ("Saidas Prev.", 1.8, "R"),
                ("Saldo Liquido", 1.8, "R"),
                ("Margem", 1.0, "R"),
            ],
            linhas=linhas_emp,
        )

    if "categoria" in dp.columns:
        pdf.secao("4. CONSOLIDADO PREVISTO POR CATEGORIA (ENTRADAS E SAIDAS)")
        cat_grp = (
            dp.groupby("categoria", as_index=False)
            .agg(entradas=("credito_previsto", "sum"), saidas=("debito_previsto", "sum"), saldo=("saldo_previsto", "sum"))
        )
        cat_grp["part_sai"] = np.where(indicadores["total_saidas"] > 0, cat_grp["saidas"] / indicadores["total_saidas"] * 100.0, 0.0)
        cat_grp["part_ent"] = np.where(indicadores["total_entradas"] > 0, cat_grp["entradas"] / indicadores["total_entradas"] * 100.0, 0.0)
        cat_grp = cat_grp.sort_values(["saidas", "entradas"], ascending=False)

        linhas_cat = []
        for _, r in cat_grp.iterrows():
            c_s = azul if r["saldo"] > 0 else laranja
            linhas_cat.append([
                (str(r["categoria"]), None),
                (_formatar_moeda_br(r["entradas"]), azul if r["entradas"] > 0 else None),
                (_formatar_moeda_br(r["saidas"]), laranja if r["saidas"] > 0 else None),
                (_formatar_moeda_br(r["saldo"]), c_s),
                (f"{r['part_sai']:.1f}%", None),
                (f"{r['part_ent']:.1f}%", None),
            ])
        pdf.tabela(
            colunas=[
                ("Categoria", 2.6, "L"),
                ("Entradas Prev.", 1.7, "R"),
                ("Saidas Prev.", 1.7, "R"),
                ("Saldo Liquido", 1.7, "R"),
                ("% Sai", 0.8, "R"),
                ("% Ent", 0.8, "R"),
            ],
            linhas=linhas_cat,
        )

        top_cat_sai = cat_grp[cat_grp["saidas"] > 0].head(7)
        if not top_cat_sai.empty:
            pdf.subtitulo_grafico("Saidas Previstas por Categoria (Debitos)")
            pdf.grafico_barras_horizontais(
                [(str(r["categoria"]), float(r["saidas"])) for _, r in top_cat_sai.iterrows()],
                cor_barra=laranja,
            )

        top_cat_ent = cat_grp[cat_grp["entradas"] > 0].sort_values("entradas", ascending=False).head(7)
        if not top_cat_ent.empty:
            pdf.subtitulo_grafico("Entradas Previstas por Categoria (Creditos)")
            pdf.grafico_barras_horizontais(
                [(str(r["categoria"]), float(r["entradas"])) for _, r in top_cat_ent.iterrows()],
                cor_barra=azul,
            )

    if "subcategoria" in dp.columns:
        pdf.secao("5. TOP 10 SUBCATEGORIAS PREVISTAS (SAIDAS E ENTRADAS)")
        top_deb = dp[dp["debito_previsto"] > 0].groupby("subcategoria")["debito_previsto"].sum().sort_values(ascending=False).head(10)
        linhas_deb = [
            [
                (str(sub), None),
                (_formatar_moeda_br(val), laranja),
                (f"{(val / indicadores['total_saidas'] * 100.0) if indicadores['total_saidas'] > 0 else 0.0:.1f}%", None),
            ]
            for sub, val in top_deb.items()
        ]
        if linhas_deb:
            pdf.tabela(
                colunas=[("Subcategoria (Saidas Previstas)", 3.8, "L"), ("Total Debito", 1.8, "R"), ("% Saidas", 1.0, "R")],
                linhas=linhas_deb,
            )

        top_cred = dp[dp["credito_previsto"] > 0].groupby("subcategoria")["credito_previsto"].sum().sort_values(ascending=False).head(10)
        linhas_cred = [
            [
                (str(sub), None),
                (_formatar_moeda_br(val), azul),
                (f"{(val / indicadores['total_entradas'] * 100.0) if indicadores['total_entradas'] > 0 else 0.0:.1f}%", None),
            ]
            for sub, val in top_cred.items()
        ]
        if linhas_cred:
            pdf.tabela(
                colunas=[("Subcategoria (Entradas Previstas)", 3.8, "L"), ("Total Credito", 1.8, "R"), ("% Entradas", 1.0, "R")],
                linhas=linhas_cred,
            )


def _renderizar_corpo_unificado(
    pdf: _PDFCanvasBuilder,
    de: pd.DataFrame,
    dp: pd.DataFrame,
    indicadores: dict,
    separar_por_empresa: bool = False,
):
    azul = (0.0, 0.361, 0.725)
    laranja = (0.851, 0.373, 0.008)
    verde = (0.086, 0.502, 0.239)
    neutro = (0.14, 0.18, 0.24)

    total_ent_uni = indicadores["total_entradas"] + indicadores["prev_entradas"]
    total_sai_uni = indicadores["total_saidas"] + indicadores["prev_saidas"]
    saldo_uni = total_ent_uni - total_sai_uni
    cob_uni = (total_ent_uni / total_sai_uni) if total_sai_uni > 0 else 0.0
    margem_uni = (saldo_uni / total_ent_uni * 100.0) if total_ent_uni > 0 else 0.0

    pdf.secao("1. VISAO UNIFICADA: REALIZADO (EFETIVADO) + PROJETADO (PREVISAO)")
    pdf.grade_kpis([
        ("Entradas Totais (Real+Prev)", _formatar_moeda_br(total_ent_uni), f"Real: {_formatar_moeda_br(indicadores['total_entradas'])}", azul),
        ("Saidas Totais (Real+Prev)", _formatar_moeda_br(total_sai_uni), f"Prev: {_formatar_moeda_br(indicadores['prev_saidas'])}", laranja),
        ("Saldo Liquido Unificado", _formatar_moeda_br(saldo_uni), f"Margem: {margem_uni:.1f}%", verde if saldo_uni >= 0 else laranja),
        ("Cobertura Unificada", f"{cob_uni:.2f}x", "Entradas / Saidas (Real+Prev)", verde if cob_uni >= 1.0 else laranja),
    ])

    pdf.grade_kpis([
        ("Entradas Efetivadas", _formatar_moeda_br(indicadores["total_entradas"]), f"{indicadores['qtd_meses']} meses efetivados", azul),
        ("Saidas Efetivadas", _formatar_moeda_br(indicadores["total_saidas"]), f"{indicadores['qtd_lancamentos']} lancamentos", laranja),
        ("Entradas Previstas", _formatar_moeda_br(indicadores["prev_entradas"]), f"{indicadores['prev_meses']} meses previstos", azul),
        ("Saidas Previstas", _formatar_moeda_br(indicadores["prev_saidas"]), f"Saldo Prev: {_formatar_moeda_br(indicadores['prev_saldo'])}", verde if indicadores["prev_saldo"] >= 0 else laranja),
    ])

    if separar_por_empresa:
        empresas_uni = _listar_empresas_ordenadas(de, dp)
        if empresas_uni:
            pdf.secao("DESEMPENHO POR EMPRESA NO UNIFICADO (REAL + PREV)")
            linhas_emp_uni = []
            for emp in empresas_uni:
                de_emp = de[de["empresa"].astype(str).str.strip() == emp] if (not de.empty and "empresa" in de.columns) else pd.DataFrame()
                dp_emp = dp[dp["empresa"].astype(str).str.strip() == emp] if (not dp.empty and "empresa" in dp.columns) else pd.DataFrame()

                ent_r = float(de_emp["credito"].sum()) if not de_emp.empty else 0.0
                sai_r = float(de_emp["debito"].sum()) if not de_emp.empty else 0.0
                ent_p = float(dp_emp["credito_previsto"].sum()) if not dp_emp.empty else 0.0
                sai_p = float(dp_emp["debito_previsto"].sum()) if not dp_emp.empty else 0.0

                ent_t = ent_r + ent_p
                sai_t = sai_r + sai_p
                saldo_t = ent_t - sai_t
                margem_t = (saldo_t / ent_t * 100.0) if ent_t > 0 else 0.0
                cs = verde if saldo_t >= 0 else laranja

                linhas_emp_uni.append([
                    (emp, None),
                    (_formatar_moeda_br(ent_r), azul),
                    (_formatar_moeda_br(sai_r), laranja),
                    (_formatar_moeda_br(ent_p), azul),
                    (_formatar_moeda_br(sai_p), laranja),
                    (_formatar_moeda_br(saldo_t), cs),
                    (f"{margem_t:.1f}%", cs),
                ])

            pdf.tabela(
                colunas=[
                    ("Empresa", 1.4, "L"),
                    ("Ent. Real", 1.4, "R"),
                    ("Sai. Real", 1.4, "R"),
                    ("Ent. Prev.", 1.4, "R"),
                    ("Sai. Prev.", 1.4, "R"),
                    ("Saldo Total", 1.5, "R"),
                    ("Margem", 0.9, "R"),
                ],
                linhas=linhas_emp_uni,
            )

    serie_rows = []
    if not de.empty and "ano_mes" in de.columns:
        m_real = (
            de.groupby("ano_mes", as_index=False)
            .agg(entradas=("credito", "sum"), saidas=("debito", "sum"), saldo=("saldo", "sum"))
            .sort_values("ano_mes")
        )
        for _, r in m_real.iterrows():
            serie_rows.append({
                "ano_mes": str(r["ano_mes"]),
                "regime": "Efetivado",
                "entradas": float(r["entradas"]),
                "saidas": float(r["saidas"]),
                "saldo": float(r["saldo"]),
            })

    if not dp.empty and "ano_mes" in dp.columns:
        m_prev = (
            dp.groupby("ano_mes", as_index=False)[["credito_previsto", "debito_previsto", "saldo_previsto"]]
            .sum()
            .sort_values("ano_mes")
        )
        for _, r in m_prev.iterrows():
            serie_rows.append({
                "ano_mes": str(r["ano_mes"]),
                "regime": "Previsto",
                "entradas": float(r["credito_previsto"]),
                "saidas": float(r["debito_previsto"]),
                "saldo": float(r["saldo_previsto"]),
            })

    if serie_rows:
        pdf.secao("2. LINHA DO TEMPO UNIFICADA (HISTORICO EFETIVADO E PREVISAO)")
        df_uni = pd.DataFrame(serie_rows).sort_values(["ano_mes", "regime"])
        df_uni["saldo_acum"] = df_uni["saldo"].cumsum()
        df_uni["cobertura"] = np.where(df_uni["saidas"] > 0, df_uni["entradas"] / df_uni["saidas"], 0.0)

        linhas_uni = []
        for _, r in df_uni.iterrows():
            cs = verde if r["saldo"] >= 0 else laranja
            ca = verde if r["saldo_acum"] >= 0 else laranja
            c_reg = azul if r["regime"] == "Efetivado" else neutro
            linhas_uni.append([
                (str(r["ano_mes"]), None),
                (str(r["regime"]), c_reg),
                (_formatar_moeda_br(r["entradas"]), azul),
                (_formatar_moeda_br(r["saidas"]), laranja),
                (_formatar_moeda_br(r["saldo"]), cs),
                (_formatar_moeda_br(r["saldo_acum"]), ca),
                (f"{r['cobertura']:.2f}x", None),
            ])

        pdf.tabela(
            colunas=[
                ("Ano/Mes", 1.1, "L"),
                ("Regime", 1.0, "L"),
                ("Entradas", 1.65, "R"),
                ("Saidas", 1.65, "R"),
                ("Saldo Mes", 1.65, "R"),
                ("Saldo Acum.", 1.65, "R"),
                ("Cobert.", 0.85, "R"),
            ],
            linhas=linhas_uni,
        )

    cat_frames = []
    if not de.empty and "categoria" in de.columns:
        c_e = de.groupby("categoria", as_index=False)[["credito", "debito"]].sum()
        c_e.columns = ["categoria", "ent_real", "sai_real"]
        cat_frames.append(c_e)
    if not dp.empty and "categoria" in dp.columns:
        c_p = dp.groupby("categoria", as_index=False)[["credito_previsto", "debito_previsto"]].sum()
        c_p.columns = ["categoria", "ent_prev", "sai_prev"]
        cat_frames.append(c_p)

    if cat_frames:
        pdf.secao("3. CONSOLIDADO UNIFICADO POR CATEGORIA (EFETIVADO + PREVISTO)")
        if len(cat_frames) == 2:
            cat_m = pd.merge(cat_frames[0], cat_frames[1], on="categoria", how="outer").fillna(0.0)
        else:
            cat_m = cat_frames[0].copy()
            if "ent_real" not in cat_m.columns:
                cat_m["ent_real"] = 0.0
                cat_m["sai_real"] = 0.0
            if "ent_prev" not in cat_m.columns:
                cat_m["ent_prev"] = 0.0
                cat_m["sai_prev"] = 0.0

        cat_m["ent_total"] = cat_m["ent_real"] + cat_m["ent_prev"]
        cat_m["sai_total"] = cat_m["sai_real"] + cat_m["sai_prev"]
        cat_m["saldo_total"] = cat_m["ent_total"] - cat_m["sai_total"]
        cat_m = cat_m.sort_values(["sai_total", "ent_total"], ascending=False)

        linhas_cat = []
        for _, r in cat_m.iterrows():
            cs = azul if r["saldo_total"] > 0 else laranja
            linhas_cat.append([
                (str(r["categoria"]), None),
                (_formatar_moeda_br(r["ent_real"]), azul if r["ent_real"] > 0 else None),
                (_formatar_moeda_br(r["ent_prev"]), azul if r["ent_prev"] > 0 else None),
                (_formatar_moeda_br(r["sai_real"]), laranja if r["sai_real"] > 0 else None),
                (_formatar_moeda_br(r["sai_prev"]), laranja if r["sai_prev"] > 0 else None),
                (_formatar_moeda_br(r["saldo_total"]), cs),
            ])

        pdf.tabela(
            colunas=[
                ("Categoria", 2.2, "L"),
                ("Ent. Real", 1.5, "R"),
                ("Ent. Prev.", 1.5, "R"),
                ("Sai. Real", 1.5, "R"),
                ("Sai. Prev.", 1.5, "R"),
                ("Saldo Total", 1.6, "R"),
            ],
            linhas=linhas_cat,
        )

        top_sai_uni = cat_m[cat_m["sai_total"] > 0].head(7)
        if not top_sai_uni.empty:
            pdf.subtitulo_grafico("Saidas Totais por Categoria (Real + Previsto)")
            pdf.grafico_barras_horizontais(
                [(str(r["categoria"]), float(r["sai_total"])) for _, r in top_sai_uni.iterrows()],
                cor_barra=laranja,
            )

        top_ent_uni = cat_m[cat_m["ent_total"] > 0].sort_values("ent_total", ascending=False).head(7)
        if not top_ent_uni.empty:
            pdf.subtitulo_grafico("Entradas Totais por Categoria (Real + Previsto)")
            pdf.grafico_barras_horizontais(
                [(str(r["categoria"]), float(r["ent_total"])) for _, r in top_ent_uni.iterrows()],
                cor_barra=azul,
            )


def gerar_pdf_bytes(
    df_periodo: pd.DataFrame,
    titulo_escopo: str,
    periodo_label: str,
    df_prev: pd.DataFrame | None = None,
    logo_path: str | None = None,
) -> tuple[bytes, dict]:
    indicadores_geral = calcular_indicadores_financeiros(df_periodo, df_prev=df_prev)

    logo_bytes = _carregar_logo_bytes(logo_path)
    if logo_bytes is None:
        logo_bytes = _gerar_logo_badge_png_bytes()

    empresas = _listar_empresas_ordenadas(df_periodo, df_prev)

    # Caso 1: 1 empresa -> relatorio individual com a marca da empresa no cabecalho (INJETAQ ou DESTAQ)
    if len(empresas) <= 1:
        marca_unica = _resolver_marca_cabecalho(empresas, titulo_escopo)
        escopo_unico = empresas[0] if len(empresas) == 1 else titulo_escopo
        pdf = _PDFCanvasBuilder(
            titulo_escopo=escopo_unico,
            periodo_label=periodo_label,
            logo_png=logo_bytes,
            marca_cabecalho=marca_unica,
        )
        _renderizar_corpo_executivo(
            pdf=pdf,
            df_periodo=df_periodo,
            indicadores=indicadores_geral,
            df_prev=df_prev,
            incluir_tabela_empresas=False,
        )
        return pdf.compilar_pdf(), indicadores_geral

    # Caso 2: 2+ empresas -> PDF unico com:
    # Parte 1: INJETAQ | Parte 2: DESTAQ | Parte 3: Consolidado Unificado (somando as 2 empresas)
    emp_1 = empresas[0]
    marca_1 = _resolver_marca_cabecalho([emp_1], emp_1)
    pdf = _PDFCanvasBuilder(
        titulo_escopo=emp_1,
        periodo_label=periodo_label,
        logo_png=logo_bytes,
        marca_cabecalho=marca_1,
    )

    for idx_emp, emp in enumerate(empresas, start=1):
        df_p_emp = (
            df_periodo[df_periodo["empresa"].astype(str).str.strip() == emp].copy()
            if df_periodo is not None and not df_periodo.empty and "empresa" in df_periodo.columns
            else pd.DataFrame()
        )
        df_prev_emp = (
            df_prev[df_prev["empresa"].astype(str).str.strip() == emp].copy()
            if df_prev is not None and not df_prev.empty and "empresa" in df_prev.columns
            else None
        )
        ind_emp = calcular_indicadores_financeiros(df_p_emp, df_prev=df_prev_emp)
        marca_emp = _resolver_marca_cabecalho([emp], emp)
        pdf.iniciar_parte(
            titulo_parte=f"PARTE {idx_emp} - RELATORIO COMPLETO: {emp}",
            subtitulo_parte=f"Dados isolados da empresa {emp} | Periodo: {periodo_label}",
            escopo_parte=emp,
            marca_parte=marca_emp,
            primeira_pagina_parte=(idx_emp == 1),
        )
        _renderizar_corpo_executivo(
            pdf=pdf,
            df_periodo=df_p_emp,
            indicadores=ind_emp,
            df_prev=df_prev_emp,
            incluir_tabela_empresas=False,
        )

    escopo_soma = f"Consolidado Geral ({' + '.join(empresas)})"
    marca_soma = _resolver_marca_cabecalho(empresas, titulo_escopo)
    pdf.iniciar_parte(
        titulo_parte=f"PARTE {len(empresas) + 1} - RELATORIO CONSOLIDADO ({' + '.join(empresas)})",
        subtitulo_parte=f"Soma das empresas com desempenho separado por empresa | Periodo: {periodo_label}",
        escopo_parte=escopo_soma,
        marca_parte=marca_soma,
        primeira_pagina_parte=False,
    )
    _renderizar_corpo_executivo(
        pdf=pdf,
        df_periodo=df_periodo,
        indicadores=indicadores_geral,
        df_prev=df_prev,
        incluir_tabela_empresas=True,
    )

    return pdf.compilar_pdf(), indicadores_geral


def gerar_pdf_previsao_bytes(
    df_prev: pd.DataFrame,
    titulo_escopo: str,
    periodo_label: str,
    df_hist_ref: pd.DataFrame | None = None,
    logo_path: str | None = None,
) -> tuple[bytes, dict]:
    """Gera relatorio executivo em PDF focado especificamente nas previsoes financeiras."""
    dp = df_prev.copy() if df_prev is not None else pd.DataFrame()
    if dp.empty:
        return gerar_pdf_bytes(pd.DataFrame(), titulo_escopo, periodo_label, df_prev=None, logo_path=logo_path)

    dp["credito_previsto"] = pd.to_numeric(dp.get("credito_previsto", 0.0), errors="coerce").fillna(0.0)
    dp["debito_previsto"] = pd.to_numeric(dp.get("debito_previsto", 0.0), errors="coerce").fillna(0.0)
    dp["saldo_previsto"] = pd.to_numeric(
        dp.get("saldo_previsto", dp["credito_previsto"] - dp["debito_previsto"]), errors="coerce"
    ).fillna(0.0)

    def _calc_prev_ind(sub_dp: pd.DataFrame, esc_nome: str) -> dict:
        return calcular_indicadores_financeiros(
            pd.DataFrame({
                "ano_mes": sub_dp.get("ano_mes", ""),
                "empresa": sub_dp.get("empresa", esc_nome),
                "categoria": sub_dp.get("categoria", ""),
                "subcategoria": sub_dp.get("subcategoria", ""),
                "favorecido": sub_dp.get("subcategoria", sub_dp.get("categoria", "")),
                "credito": sub_dp["credito_previsto"],
                "debito": sub_dp["debito_previsto"],
            }),
            df_prev=sub_dp,
        )

    indicadores_geral = _calc_prev_ind(dp, titulo_escopo)

    logo_bytes = _carregar_logo_bytes(logo_path)
    if logo_bytes is None:
        logo_bytes = _gerar_logo_badge_png_bytes()

    empresas = _listar_empresas_ordenadas(dp)

    if len(empresas) <= 1:
        marca_unica = _resolver_marca_cabecalho(empresas, titulo_escopo)
        escopo_unico = f"{empresas[0]} (Previsao)" if len(empresas) == 1 else f"{titulo_escopo} (Previsao)"
        pdf = _PDFCanvasBuilder(
            titulo_escopo=escopo_unico,
            periodo_label=periodo_label,
            logo_png=logo_bytes,
            titulo_doc="RELATORIO EXECUTIVO DE PREVISAO FINANCEIRA",
            marca_cabecalho=marca_unica,
        )
        _renderizar_corpo_previsao(pdf, dp, indicadores_geral, incluir_tabela_empresas=False)
        return pdf.compilar_pdf(), indicadores_geral

    emp_1 = empresas[0]
    pdf = _PDFCanvasBuilder(
        titulo_escopo=f"{emp_1} (Previsao)",
        periodo_label=periodo_label,
        logo_png=logo_bytes,
        titulo_doc="RELATORIO EXECUTIVO DE PREVISAO FINANCEIRA",
        marca_cabecalho=_resolver_marca_cabecalho([emp_1], emp_1),
    )

    for idx_emp, emp in enumerate(empresas, start=1):
        dp_emp = dp[dp["empresa"].astype(str).str.strip() == emp].copy()
        ind_emp = _calc_prev_ind(dp_emp, emp)
        pdf.iniciar_parte(
            titulo_parte=f"PARTE {idx_emp} - PREVISAO COMPLETA: {emp}",
            subtitulo_parte=f"Previsao isolada da empresa {emp} | Periodo: {periodo_label}",
            escopo_parte=f"{emp} (Previsao)",
            marca_parte=_resolver_marca_cabecalho([emp], emp),
            primeira_pagina_parte=(idx_emp == 1),
        )
        _renderizar_corpo_previsao(pdf, dp_emp, ind_emp, incluir_tabela_empresas=False)

    escopo_soma = f"Consolidado Geral ({' + '.join(empresas)}) (Previsao)"
    pdf.iniciar_parte(
        titulo_parte=f"PARTE {len(empresas) + 1} - PREVISAO CONSOLIDADA ({' + '.join(empresas)})",
        subtitulo_parte=f"Previsao somada com separacao por empresa | Periodo: {periodo_label}",
        escopo_parte=escopo_soma,
        marca_parte=_resolver_marca_cabecalho(empresas, titulo_escopo),
        primeira_pagina_parte=False,
    )
    _renderizar_corpo_previsao(pdf, dp, indicadores_geral, incluir_tabela_empresas=True)

    return pdf.compilar_pdf(), indicadores_geral


def gerar_pdf_unificado_bytes(
    df_efetivado: pd.DataFrame,
    df_prev: pd.DataFrame,
    titulo_escopo: str,
    periodo_label: str,
    logo_path: str | None = None,
) -> tuple[bytes, dict]:
    """Gera relatorio PDF unificado combinando dados efetivados (realizados) e previsao."""
    de = df_efetivado.copy() if df_efetivado is not None else pd.DataFrame()
    dp = df_prev.copy() if df_prev is not None else pd.DataFrame()

    if not de.empty:
        de["credito"] = pd.to_numeric(de.get("credito", 0.0), errors="coerce").fillna(0.0)
        de["debito"] = pd.to_numeric(de.get("debito", 0.0), errors="coerce").fillna(0.0)
        de["saldo"] = de["credito"] - de["debito"]

    if not dp.empty:
        dp["credito_previsto"] = pd.to_numeric(dp.get("credito_previsto", 0.0), errors="coerce").fillna(0.0)
        dp["debito_previsto"] = pd.to_numeric(dp.get("debito_previsto", 0.0), errors="coerce").fillna(0.0)
        dp["saldo_previsto"] = pd.to_numeric(
            dp.get("saldo_previsto", dp["credito_previsto"] - dp["debito_previsto"]), errors="coerce"
        ).fillna(0.0)

    indicadores = calcular_indicadores_financeiros(de, df_prev=dp)

    logo_bytes = _carregar_logo_bytes(logo_path)
    if logo_bytes is None:
        logo_bytes = _gerar_logo_badge_png_bytes()

    empresas = _listar_empresas_ordenadas(de, dp)

    if len(empresas) <= 1:
        marca_unica = _resolver_marca_cabecalho(empresas, titulo_escopo)
        escopo_unico = f"{empresas[0]} (Efetivado + Previsto)" if len(empresas) == 1 else f"{titulo_escopo} (Efetivado + Previsto)"
        pdf = _PDFCanvasBuilder(
            titulo_escopo=escopo_unico,
            periodo_label=periodo_label,
            logo_png=logo_bytes,
            titulo_doc="RELATORIO UNIFICADO: EFETIVADO + PREVISAO",
            marca_cabecalho=marca_unica,
        )
        _renderizar_corpo_unificado(pdf, de, dp, indicadores, separar_por_empresa=False)
    else:
        emp_1 = empresas[0]
        pdf = _PDFCanvasBuilder(
            titulo_escopo=f"{emp_1} (Efetivado + Previsto)",
            periodo_label=periodo_label,
            logo_png=logo_bytes,
            titulo_doc="RELATORIO UNIFICADO: EFETIVADO + PREVISAO",
            marca_cabecalho=_resolver_marca_cabecalho([emp_1], emp_1),
        )

        for idx_emp, emp in enumerate(empresas, start=1):
            de_emp = de[de["empresa"].astype(str).str.strip() == emp].copy() if (not de.empty and "empresa" in de.columns) else pd.DataFrame()
            dp_emp = dp[dp["empresa"].astype(str).str.strip() == emp].copy() if (not dp.empty and "empresa" in dp.columns) else pd.DataFrame()
            ind_emp = calcular_indicadores_financeiros(de_emp, df_prev=dp_emp)
            pdf.iniciar_parte(
                titulo_parte=f"PARTE {idx_emp} - RELATORIO COMPLETO: {emp}",
                subtitulo_parte=f"Efetivado + Previsto isolado da empresa {emp} | Periodo: {periodo_label}",
                escopo_parte=f"{emp} (Efetivado + Previsto)",
                marca_parte=_resolver_marca_cabecalho([emp], emp),
                primeira_pagina_parte=(idx_emp == 1),
            )
            _renderizar_corpo_unificado(pdf, de_emp, dp_emp, ind_emp, separar_por_empresa=False)

        escopo_soma = f"Consolidado Geral ({' + '.join(empresas)}) (Efetivado + Previsto)"
        pdf.iniciar_parte(
            titulo_parte=f"PARTE {len(empresas) + 1} - RELATORIO UNIFICADO ({' + '.join(empresas)})",
            subtitulo_parte=f"Consolidado Realizado + Previsto somando as empresas | Periodo: {periodo_label}",
            escopo_parte=escopo_soma,
            marca_parte=_resolver_marca_cabecalho(empresas, titulo_escopo),
            primeira_pagina_parte=False,
        )
        _renderizar_corpo_unificado(pdf, de, dp, indicadores, separar_por_empresa=True)

    total_ent_uni = indicadores["total_entradas"] + indicadores["prev_entradas"]
    total_sai_uni = indicadores["total_saidas"] + indicadores["prev_saidas"]
    saldo_uni = total_ent_uni - total_sai_uni
    cob_uni = (total_ent_uni / total_sai_uni) if total_sai_uni > 0 else 0.0

    return pdf.compilar_pdf(), {
        **indicadores,
        "unificado_entradas": total_ent_uni,
        "unificado_saidas": total_sai_uni,
        "unificado_saldo": saldo_uni,
        "unificado_cobertura": cob_uni,
    }