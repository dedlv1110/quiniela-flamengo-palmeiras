import os
import json
import time
from datetime import datetime, timedelta
import pandas as pd
import streamlit as st

DATA_FILE = "apuestas.csv"
CONFIG_FILE = "config.json"

DEFAULT_CONFIG = {
    "min_apuesta": 5.0,
    "max_ganadores": 3,
    "porcentajes_1": [100],
    "porcentajes_2": [70,30],
    "porcentajes_3": [50,30,20],
    "resultado": None,   # {"fla": int, "pal": int}
    "close_at": None     # ISO string in local time, e.g. "2025-11-02T19:30:00-05:00"
}

# --- Helpers ---
def load_config():
    cfg = DEFAULT_CONFIG.copy()
    # 1) from file
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                file_cfg = json.load(f)
                cfg.update(file_cfg or {})
        except Exception:
            pass
    # 2) from secrets (overrides if present)
    s = st.secrets if hasattr(st, "secrets") else {}
    def get_secret(key, default=None):
        try:
            return s.get(key, default)
        except Exception:
            return default
    if get_secret("min_apuesta") is not None:
        cfg["min_apuesta"] = float(get_secret("min_apuesta"))
    if get_secret("max_ganadores") is not None:
        cfg["max_ganadores"] = int(get_secret("max_ganadores"))
    if get_secret("porcentajes_1") is not None:
        cfg["porcentajes_1"] = list(map(int, str(get_secret("porcentajes_1")).split(",")))
    if get_secret("porcentajes_2") is not None:
        cfg["porcentajes_2"] = list(map(int, str(get_secret("porcentajes_2")).split(",")))
    if get_secret("porcentajes_3") is not None:
        cfg["porcentajes_3"] = list(map(int, str(get_secret("porcentajes_3")).split(",")))
    if get_secret("close_at") is not None:
        cfg["close_at"] = str(get_secret("close_at"))
    return cfg

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

def load_data():
    if not os.path.exists(DATA_FILE):
        return pd.DataFrame(columns=["timestamp","nombre","flamengo","palmeiras","monto","metodo","telefono"])
    return pd.read_csv(DATA_FILE)

def append_bet(row_dict):
    df = load_data()
    df = pd.concat([df, pd.DataFrame([row_dict])], ignore_index=True)
    df.to_csv(DATA_FILE, index=False)

def bets_closed(cfg):
    if not cfg.get("close_at"):
        return False
    try:
        ts = pd.to_datetime(cfg["close_at"])
        return pd.Timestamp.now(tz=ts.tz) > ts
    except Exception:
        return False

def score_entry(predF, predP, realF, realP):
    predDiff = predF - predP
    realDiff = realF - realP
    winnerPred = (predDiff > 0) - (predDiff < 0)
    winnerReal = (realDiff > 0) - (realDiff < 0)
    err = abs(predF - realF) + abs(predP - realP)
    if predF == realF and predP == realP:
        return 5, 0
    if winnerPred == winnerReal and abs(predDiff) == abs(realDiff):
        return 3, err
    if winnerPred == winnerReal:
        return 1, err
    return 0, err

def leaderboard(df, cfg):
    total = float(df["monto"].sum()) if not df.empty else 0.0
    res = cfg.get("resultado")
    # --- Ensure core columns exist to avoid KeyError downstream
    for col in ["pts", "err"]:
        if col not in df.columns:
            df[col] = None

    if not res or "fla" not in res or "pal" not in res:
        # Rank by timestamp as placeholder
        if not df.empty:
            df_sorted = df.sort_values("timestamp", ascending=True).copy()
        else:
            df_sorted = df.copy()
        # guarantee columns present even if df is empty
        for col in ["pts", "err"]:
            if col not in df_sorted.columns:
                df_sorted[col] = None
        return {"has_result": False, "pozo": total, "ranked": df_sorted}

    # With result → compute points
    realF, realP = int(res["fla"]), int(res["pal"])
    work = df.copy()
    if not work.empty:
        work["pts"], work["err"] = zip(*work.apply(lambda r: score_entry(int(r["flamengo"]), int(r["palmeiras"]), realF, realP), axis=1))
        # For tie-break: earlier timestamp wins
        work["ts_num"] = pd.to_datetime(work["timestamp"]).astype("int64")
        work = work.sort_values(by=["pts","err","ts_num"], ascending=[False, True, True]).reset_index(drop=True)
    else:
        work["pts"], work["err"] = None, None
    maxW = max(1, min(3, int(cfg.get("max_ganadores", 3))))
    winners = work.head(maxW).copy()
    # payout
    pct_map = {
        1: cfg.get("porcentajes_1", [100]),
        2: cfg.get("porcentajes_2", [70,30]),
        3: cfg.get("porcentajes_3", [50,30,20])
    }
    pcts = pct_map.get(len(winners), [100])
    premios = []
    for i,(idx,row) in enumerate(winners.iterrows()):
        pct = pcts[i] if i < len(pcts) else 0
        premios.append({
            "pos": i+1,
            "nombre": row["nombre"],
            "monto": round(total * pct / 100),
            "pct": pct
        })
    return {"has_result": True, "pozo": total, "ranked": work, "winners": premios, "resultado": {"flamengo": realF, "palmeiras": realP}}

# --- UI ---
st.set_page_config(page_title="Quiniela Flamengo vs Palmeiras", page_icon="⚽", layout="centered")

st.title("⚽ Quiniela: Flamengo vs Palmeiras")
cfg = load_config()

st.caption(f"Apuesta mínima S/ {cfg['min_apuesta']} · Máx. ganadores: {cfg['max_ganadores']}")

tab_apuesta, tab_ranking, tab_admin = st.tabs(["📝 Apostar", "🏆 Ranking & Pozo", "🔐 Admin"])

with tab_apuesta:
    st.subheader("Tu pronóstico")
    if bets_closed(cfg):
        st.warning("Las apuestas están cerradas.")
    else:
        with st.form("apostar"):
            nombre = st.text_input("Nombre y apellido", "")
            col1, col2 = st.columns(2)
            with col1:
                flamengo = st.number_input("Goles Flamengo", min_value=0, step=1, value=0)
            with col2:
                palmeiras = st.number_input("Goles Palmeiras", min_value=0, step=1, value=0)
            col3, col4 = st.columns(2)
            with col3:
                monto = st.number_input("Monto (S/)", min_value=float(cfg["min_apuesta"]), step=1.0, value=float(cfg["min_apuesta"]))
            with col4:
                metodo = st.selectbox("Método de pago", ["Yape", "Plin", "Efectivo", "Otro"])
            telefono = st.text_input("Teléfono (opcional)", "")
            enviar = st.form_submit_button("Enviar pronóstico")
        if enviar:
            if len(nombre.strip()) < 2:
                st.error("Nombre inválido")
            else:
                now = pd.Timestamp.now().isoformat()
                row = {
                    "timestamp": now,
                    "nombre": nombre.strip(),
                    "flamengo": int(flamengo),
                    "palmeiras": int(palmeiras),
                    "monto": float(monto),
                    "metodo": metodo,
                    "telefono": telefono.strip()
                }
                append_bet(row)
                st.success("¡Registrado! Suerte 🍀")
                st.balloons()

with tab_ranking:
    st.subheader("Tabla en vivo")
    df = load_data()
    lb = leaderboard(df, cfg)
    st.info(f"Pozo acumulado: S/ {lb['pozo']:.2f}")
    if lb["has_result"]:
        st.success(f"Resultado final: Flamengo {lb['resultado']['flamengo']} – Palmeiras {lb['resultado']['palmeiras']}")
    # Ensure columns exist before selecting
    ranked_df = lb["ranked"].copy()
    for c in ["pts","err"]:
        if c not in ranked_df.columns:
            ranked_df[c] = None
    st.dataframe(ranked_df[["nombre","flamengo","palmeiras","monto","pts","err"]].fillna("-"), use_container_width=True)
    if lb.get("winners"):
        st.markdown("### Ganadores")
        for w in lb["winners"]:
            st.write(f"**{w['pos']}º** {w['nombre']} — **S/ {w['monto']}** ({w['pct']}%)")

with tab_admin:
    st.subheader("Panel administrador")
    admin_token = st.text_input("Admin token", type="password", help="Define uno en config.json o en Streamlit Secrets")
    valid = False
    # check token in secrets or config file
    secret_token = None
    try:
        secret_token = st.secrets.get("admin_token")
    except Exception:
        secret_token = None
    file_token = None
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE,"r",encoding="utf-8") as f:
                file_token = json.load(f).get("admin_token")
        except Exception:
            pass
    expected = secret_token or file_token or "SECRETO-123"
    valid = (admin_token == expected)

    if not valid:
        st.warning("Ingresa el token para continuar.")
        st.stop()

    st.markdown("#### Resultado final")
    c1, c2 = st.columns(2)
    with c1:
        res_f = st.number_input("Goles Flamengo (final)", min_value=0, step=1, value=int((cfg.get("resultado") or {}).get("fla", 0)))
    with c2:
        res_p = st.number_input("Goles Palmeiras (final)", min_value=0, step=1, value=int((cfg.get("resultado") or {}).get("pal", 0)))
    if st.button("Guardar resultado"):
        cfg["resultado"] = {"fla": int(res_f), "pal": int(res_p)}
        save_config(cfg)
        st.success("Resultado guardado")
        time.sleep(0.4)
        st.experimental_rerun()

    st.markdown("#### Configuración")
    min_ap = st.number_input("Apuesta mínima (S/)", min_value=1.0, value=float(cfg["min_apuesta"]), step=1.0)
    max_w = st.selectbox("Máximo de ganadores", [1,2,3], index=[1,2,3].index(int(cfg["max_ganadores"])) if int(cfg["max_ganadores"]) in [1,2,3] else 2)
    close_at = st.text_input("Cierre de apuestas (ISO, ej. 2025-11-02T19:30:00-05:00)", value=cfg.get("close_at") or "")
    colp1, colp2, colp3 = st.columns(3)
    with colp1:
        p1 = st.text_input("Porcentajes (1 ganador)", value=",".join(map(str, cfg["porcentajes_1"])))
    with colp2:
        p2 = st.text_input("Porcentajes (2 ganadores)", value=",".join(map(str, cfg["porcentajes_2"])))
    with colp3:
        p3 = st.text_input("Porcentajes (3 ganadores)", value=",".join(map(str, cfg["porcentajes_3"])))

    if st.button("Guardar configuración"):
        cfg["min_apuesta"] = float(min_ap)
        cfg["max_ganadores"] = int(max_w)
        cfg["close_at"] = close_at.strip() or None
        try:
            cfg["porcentajes_1"] = list(map(int, p1.split(",")))
            cfg["porcentajes_2"] = list(map(int, p2.split(",")))
            cfg["porcentajes_3"] = list(map(int, p3.split(",")))
        except Exception:
            st.error("Revisa los porcentajes (usa comas).")
            st.stop()
        save_config(cfg)
        st.success("Configuración guardada")
        time.sleep(0.4)
        st.experimental_rerun()
