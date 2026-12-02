import base64
from pathlib import Path
import streamlit as st

# Paleta extraída do logotipo INJETAQ / DESTAQ
COR_AZUL_PRINCIPAL = "#005CB9"
COR_AZUL_CLARO = "#2986E5"
COR_LARANJA_PRINCIPAL = "#F36F21"
COR_LARANJA_CLARO = "#FF8533"

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
LOGO_DESTINO = ASSETS_DIR / "logo_injetaq_destaq.jpg"

LOGO_PATHS = [
    LOGO_DESTINO,
    ASSETS_DIR / "logo_injetaq_destaq_2.jpg",
    ASSETS_DIR / "logo_injetaq_destaq.jpeg",
    ASSETS_DIR / "logo_injetaq_destaq.png",
    BASE_DIR / "logo_injetaq_destaq_2.jpg",
    BASE_DIR / "logo_injetaq_destaq.jpg",
    BASE_DIR / "logo_injetaq_destaq.jpeg",
    BASE_DIR / "logo_injetaq_destaq.png",
]


def obter_caminho_logo() -> Path | None:
    for p in LOGO_PATHS:
        if p.exists():
            return p
    return None


def obter_logo_base64() -> tuple[str | None, str]:
    caminho = obter_caminho_logo()
    if caminho is None:
        return None, "jpeg"
    ext = caminho.suffix.lower().lstrip(".")
    mime_sub = "png" if ext == "png" else "jpeg"
    dados = caminho.read_bytes()
    return base64.b64encode(dados).decode("utf-8"), mime_sub


def aplicar_tema_corporativo():
    """Aplica CSS adaptável aos temas Light e Dark com a paleta Azul (#005CB9) e Laranja (#F36F21)."""
    st.markdown(
        f"""
        <style>
        :root {{
            --taq-blue: {COR_AZUL_PRINCIPAL};
            --taq-blue-soft: {COR_AZUL_CLARO};
            --taq-orange: {COR_LARANJA_PRINCIPAL};
            --taq-orange-soft: {COR_LARANJA_CLARO};
        }}

        div.stButton > button[kind="primary"],
        div.stDownloadButton > button[kind="primary"] {{
            background-color: {COR_AZUL_PRINCIPAL} !important;
            border-color: {COR_AZUL_PRINCIPAL} !important;
            color: #FFFFFF !important;
            font-weight: 600;
        }}
        div.stButton > button[kind="primary"]:hover,
        div.stDownloadButton > button[kind="primary"]:hover {{
            background-color: {COR_LARANJA_PRINCIPAL} !important;
            border-color: {COR_LARANJA_PRINCIPAL} !important;
            color: #FFFFFF !important;
        }}

        button[data-baseweb="tab"][aria-selected="true"] {{
            color: {COR_AZUL_PRINCIPAL} !important;
            border-bottom-color: {COR_LARANJA_PRINCIPAL} !important;
            font-weight: 700 !important;
        }}

        div[data-testid="stMetric"] {{
            border-left: 4px solid {COR_AZUL_PRINCIPAL};
            padding: 8px 12px;
            border-radius: 6px;
            background-color: rgba(0, 92, 185, 0.04);
        }}

        .taq-header {{
            display: flex;
            align-items: center;
            gap: 18px;
            padding: 10px 16px;
            margin-bottom: 14px;
            border-radius: 10px;
            border-left: 6px solid {COR_LARANJA_PRINCIPAL};
            background: linear-gradient(90deg, rgba(0, 92, 185, 0.08) 0%, rgba(243, 111, 33, 0.06) 100%);
        }}
        .taq-header img {{
            height: 62px;
            width: auto;
            border-radius: 6px;
            background: #FFFFFF;
            padding: 4px 8px;
            box-shadow: 0 1px 4px rgba(0,0,0,0.12);
        }}
        .taq-header-title {{
            font-size: 1.55rem;
            font-weight: 800;
            color: {COR_AZUL_PRINCIPAL};
            line-height: 1.2;
        }}
        .taq-header-sub {{
            font-size: 0.88rem;
            opacity: 0.85;
            margin-top: 2px;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def renderizar_cabecalho():
    """Renderiza o cabeçalho com o logotipo INJETAQ / DESTAQ."""
    logo_b64, mime_sub = obter_logo_base64()
    img_html = (
        f'<img src="data:image/{mime_sub};base64,{logo_b64}" alt="Logo Injetaq Destaq" />'
        if logo_b64
        else ""
    )

    st.markdown(
        f'<div class="taq-header">'
        f'{img_html}'
        f'<div>'
        f'<div class="taq-header-title">Gestão de Rateio e Previsão Financeira</div>'
        f'<div class="taq-header-sub">INJETAQ &amp; DESTAQ — Tecnologia de Alta Qualidade</div>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def renderizar_logo_sidebar():
    """Exibe o logotipo no topo da barra lateral e permite configurar/trocar a imagem pela interface."""
    logo_b64, mime_sub = obter_logo_base64()
    if logo_b64:
        st.markdown(
            f'<div style="background:#FFFFFF; padding:8px; border-radius:8px; text-align:center; '
            f'margin-bottom:10px; border:1px solid rgba(0,92,185,0.2);">'
            f'<img src="data:image/{mime_sub};base64,{logo_b64}" style="max-width:100%; height:auto;" />'
            f'</div>',
            unsafe_allow_html=True,
        )

    with st.expander("Configurar Logo" if not logo_b64 else "Alterar Logo", expanded=(not logo_b64)):
        up_logo = st.file_uploader(
            "Selecione o logo (JPG/PNG):",
            type=["jpg", "jpeg", "png"],
            key="uploader_logo_corporativo",
        )
        if up_logo is not None:
            ASSETS_DIR.mkdir(parents=True, exist_ok=True)
            LOGO_DESTINO.write_bytes(up_logo.getvalue())
            st.success("Logo salvo!")
            st.rerun()