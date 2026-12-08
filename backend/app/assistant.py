"""
Module 3 - AI Safety Assistant (retrieval-augmented).

Pipeline for every message:
  1. Discreet mode: if the message contains the user's safe phrase -> silent SOS + innocuous reply.
  2. Understanding: NLP intent classifier (TF-IDF + Logistic Regression) + danger keywords.
  3. Retrieval:  (a) TF-IDF search over the curated safety knowledge base (data/safety_kb.json),
                 (b) live location intelligence - predicted risk, coverage, explanation,
                 (c) nearby emergency resources (real OpenStreetMap police / hospitals / fire stations).
  4. Escalation: explicit danger -> SOS to trusted contacts (real delivery status reported).
  5. Generation: the configured NVIDIA NIM or optional Anthropic provider writes the reply grounded ONLY in the
                 retrieved context; otherwise (or if the API fails) the built-in NLP composer writes it from the
                 same retrieved context. The response always says which engine answered.
  6. Persistence: messages are stored per conversation; users can delete conversations.
"""
from __future__ import annotations

import json
import os
import re

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics.pairwise import linear_kernel
from sklearn.pipeline import FeatureUnion, make_pipeline

from .config import DATA_DIR, HELPLINES
from .db import get_db, jload, now_iso, row, rows
from .risk_engine import engine
from .schemas import ChatIn
from .security import current_user
from .services import create_emergency, fresh_user
from .agent_graph import graph_status, run_workflow
from .nlp_intelligence import evaluate_nlp, nlp
from .rag_pipeline import evaluate_retrieval, rag_index
from .llm_provider import generate_reply

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

# ================================================================ 1. intent model
TRAIN = {
    "emergency": ["help me", "i am in danger", "someone is attacking me", "emergency", "call police now",
                  "send sos", "i need help right now", "save me", "he is hurting me", "being attacked",
                  "please help urgent", "i'm scared someone grabbed me", "i need emergency assistance",
                  "emergency assistance needed", "i need urgent help"],
    "followed": ["stalker outside my house", "a man waiting outside my hostel every day", "someone is following me", "i think i'm being followed", "a man keeps walking behind me",
                 "a car is following me", "stranger staring and following", "creepy guy near me",
                 "someone is stalking me", "a bike has been behind me for a while"],
    "unsafe": ["i feel unsafe", "i'm scared", "i feel uncomfortable here", "i am nervous", "this place feels wrong",
               "i don't feel safe", "i feel afraid", "something feels off"],
    "travel_alone": ["i am travelling alone", "travelling alone tonight", "i'm traveling alone", "solo trip",
                     "going alone at night", "walking home alone", "commuting alone late", "travelling by myself"],
    "safe_place": ["find a safe place nearby", "where can i go right now", "where can i go to be safe", "safe place near me", "where should i hide",
                   "nearest safe spot", "somewhere safe to wait", "where can i take shelter"],
    "risk_here": ["is this area safe", "how safe is my location", "is it safe here", "risk level here",
                  "am i in a dangerous area", "what is the risk around me", "is this place unsafe at night",
                  "safety of current location", "is my area risky", "is my current location safe"],
    "explain_risk": ["why is this area high risk", "why is it marked red", "what factors make it risky",
                     "explain the risk", "why critical", "reason for the risk score", "how did you predict this",
                     "why is this area risky", "why is it unsafe", "what makes this area unsafe", "explain why"],
    "route": ["safest route home", "which way should i go", "recommend a safe route", "is there a safer path",
              "how do i get home safely", "avoid unsafe areas on my way", "plan my journey", "best route at night",
              "find a safer route", "safer route"],
    "police": ["nearest police station", "where is the police", "police near me", "find police",
               "closest police station", "i want to report to police", "how do i file a complaint", "zero fir"],
    "hospital": ["nearest hospital", "i am injured", "need a doctor", "hospital near me", "ambulance",
                 "medical help", "closest clinic", "i'm bleeding"],
    "helpline": ["helpline number", "women helpline", "what number should i call", "emergency numbers",
                 "who do i call", "phone number for help"],
    "share": ["share my location", "let my family track me", "follow me", "send my location to my sister",
              "turn on live location", "share live location with contacts"],
    "checkin": ["set a check in timer", "remind me to check in", "how does check in work", "safety timer",
                "check on me in 10 minutes", "i reached home"],
    "cab": ["is it safe to take an auto", "cab safety tips", "taking an uber alone", "auto driver taking wrong route",
            "cab driver behaving weird", "ride safety"],
    "harassment": ["someone is harassing me", "a man touched me", "eve teasing", "catcalling", "he is passing comments",
                   "groping on the bus", "men passing comments at the bus stop", "someone groped me"],
    "tips": ["safety tips", "how to stay safe at night", "tips for walking alone", "what should i do to be safe",
             "general safety advice"],
    "domestic": ["my husband hits me", "my boyfriend beats me", "my partner is abusive", "violence at home",
                 "my in-laws harass me for dowry", "he slaps me at home", "domestic violence", "i am abused at home",
                 "my father beats my mother", "my partner threatens to hurt me", "i am not safe at home"],
    "cyber": ["someone is threatening me online", "he is leaking my photos", "fake profile with my pictures",
              "blackmailing me with photos", "threatening messages on instagram", "cyber stalking",
              "someone hacked my account", "morphed photos of me online", "sextortion", "abusive messages on whatsapp"],
    "greeting": ["hi", "hello", "hey", "good evening", "who are you", "what can you do", "thanks", "thank you"],
}
# Hinglish / colloquial phrases and brand names mapped to the vocabulary of the intents and the knowledge base.
# The original words are kept; the mapped terms are appended (query expansion), so nothing is lost.
SYNONYMS = [
    (r"\b(peecha|pichha|picha)\b", "following me"), (r"\b(bachao|bachaao|madad)\b", "help me"),
    (r"\b(darr?|dar lag|frightened|terrified|afraid|panick?(ing|ed)?|anxious)\b", "scared unsafe"), (r"\b(chhed|chhedkhani|chedkhani)\b", "harassment eve teasing"),
    (r"\b(uber|ola|rapido|taxi|cabbie)\b", "cab driver ride"), (r"\bauto(rickshaw)?\b", "auto cab ride"),
    (r"\b(insta(gram)?|whatsapp|snapchat|facebook|telegram|twitter|dm|dms)\b", "online social media cyber"),
    (r"\b(nudes?|morph(ed)?|leak(ing|ed)?|blackmail(ing)?|hack(ed)?)\b", "cyber online threats photos"),
    (r"\b(husband|boyfriend|in-?laws?|partner|fianc[eé]e?)\b.*\b(hit|hits|beat|beats|slap|slaps|abuse|abuses|hurt|hurts|threaten)",
     "domestic violence abuse at home"),
    (r"\b(stalker|stalking|stalks)\b", "following stalking"), (r"\b(grop(ed|ing)|touched me|flash(ed|ing))\b", "harassment"),
    (r"(different way|wrong (way|route|direction)|changed (the )?route|wo?n'?t stop|not stopping|diverted|off route)",
     "driver taking a wrong route"),
    (r"\b(spiked|drugged)\b", "drink spiked party"), (r"\b(pg|hostel|landlord|flatmate|roommate)\b", "pg hostel accommodation"),
    (r"\b(bleed(ing)?|hurt|injur(ed|y))\b", "injured medical"), (r"\b(fir|complaint)\b", "police report"),
]


def normalize(text: str) -> str:
    t = text.lower()
    extra = [rep for pat, rep in SYNONYMS if re.search(pat, t)]
    return t + (" " + " ".join(extra) if extra else "")


_pipe = make_pipeline(
    FeatureUnion([("w", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                  ("c", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True))]),
    LogisticRegression(max_iter=4000, C=8))
_X, _y = zip(*[(normalize(t), k) for k, ts in TRAIN.items() for t in ts])
_pipe.fit(_X, _y)

DANGER_WORDS = ("help me", "attack", "rape", "kidnap", "grabbed", "hurting me", "send sos", "in danger",
                "emergency assistance", "save me")


def classify(text: str):
    t = normalize(text)
    proba = _pipe.predict_proba([t])[0]
    k = int(proba.argmax())
    intent, conf = _pipe.classes_[k], float(proba[k])
    if any(w in t for w in DANGER_WORDS) and intent != "emergency":
        intent, conf = "emergency", max(conf, 0.6)
    if conf < 0.15:
        intent = "fallback"
    return intent, round(conf, 2)


# ================================================================ 2. retrieval
class KnowledgeBase:
    def __init__(self):
        kb = json.loads((DATA_DIR / "safety_kb.json").read_text(encoding="utf-8"))
        self.meta = kb["meta"]
        self.docs = kb["documents"]
        corpus = [f"{d['title']} {d['tags']} {d['tags']} {' '.join(d.get('questions', []))} {d['text']}" for d in self.docs]
        # hybrid lexical retrieval: word n-grams (exact terms) + character n-grams (typos, word forms
        # such as stalker/stalking, beats/beat); scores are averaged.
        self.vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
        self.M = self.vec.fit_transform(corpus)
        self.cvec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self.C = self.cvec.fit_transform(corpus)

    def _sims(self, q: str):
        return 0.6 * linear_kernel(self.vec.transform([q]), self.M).ravel() + \
            0.4 * linear_kernel(self.cvec.transform([q]), self.C).ravel()

    def search(self, query: str, k: int = 3, min_score: float = 0.06, expansion: str = "", expansion_weight: float = 0.3):
        if not query.strip():
            return []
        q = normalize(query)
        sims = self._sims(q)
        if expansion:
            sims = (sims + expansion_weight * self._sims(expansion)) / (1 + expansion_weight)
        out = []
        for i in np.argsort(-sims)[:k]:
            if sims[i] < min_score:
                break
            d = self.docs[i]
            out.append({"id": d["id"], "title": d["title"], "text": d["text"], "score": round(float(sims[i]), 3)})
        return out


_kb: KnowledgeBase | None = None


def kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


INTENT_QUERY = {      # extra retrieval terms per intent
    "emergency": "immediate danger emergency help 112", "followed": "followed following stalking",
    "unsafe": "feel unsafe scared", "travel_alone": "travelling alone night walking",
    "safe_place": "safe place nearby refuge", "risk_here": "risk level meaning", "explain_risk": "risk level meaning",
    "route": "route travelling alone", "police": "report police zero fir", "hospital": "injured medical",
    "helpline": "helpline numbers", "share": "follow me live location", "checkin": "check in timer",
    "cab": "cab auto ride", "harassment": "harassment eve teasing report", "tips": "walking night travelling alone",
    "domestic": "domestic violence abuse home 181 protection officer", "cyber": "online threats cyber stalking 1930",
}


def retrieve_context(text: str, intent: str, lat, lon) -> dict:
    eng = engine()
    intent_name, conf = intent if isinstance(intent, tuple) else (intent, 1.0)
    # the intent's terms only nudge the ranking (weight 0.3) and only when the classifier is fairly sure
    exp = INTENT_QUERY.get(intent_name, "") if conf >= 0.3 else ""
    ctx = {"helplines": HELPLINES, "retrieved": kb().search(text, expansion=exp)}
    # The existing retriever remains the compatibility path; this adds the
    # optional semantic index and its auditable citations to the same context.
    ctx["rag"] = rag_index().search(text, k=4, threshold=0.10)
    ctx["retrieval_status"] = "ok" if ctx["retrieved"] else "no_match"
    if lat is not None and lon is not None:
        risk = eng.point_risk(lat, lon)
        ctx["risk"] = risk
        ctx["police"] = eng.nearby(lat, lon, "police", 3, 5)
        ctx["hospital"] = eng.nearby(lat, lon, "hospital", 3, 5)
        ctx["fire_station"] = eng.nearby(lat, lon, "fire_station", 1, 5)
    else:
        ctx["location_status"] = "not_shared"
    return ctx


def _fmt_res(r):
    return f"{r['name']} - {r['distance_km']} km" + (f" (tel {r['phone']})" if r.get("phone") else "")


def _risk_line(risk):
    if not risk:
        return None
    if risk.get("status") != "ok":
        return risk.get("message") or "Insufficient Data for this location."
    p, cov = risk["prediction"], risk.get("coverage", {})
    return (f"Predicted risk here now ({risk['time_bucket']}, {risk['day_type']}): **{p['level']}** "
            f"(score {p['score']:.0f}/100, confidence {p['confidence'] * 100:.0f}%, data coverage {cov.get('level', '?')}). "
            "This is an AI estimate from past reports, not a guarantee.")


def _tip(ctx, n=1):
    """First sentences of the best retrieved knowledge-base document(s)."""
    out = []
    for d in ctx.get("retrieved", [])[:n]:
        sents = [s.strip() for s in d["text"].split(". ") if s.strip()]
        out.append(". ".join(sents[:3]).rstrip(".") + ".")
    return out


# ================================================================ 3. built-in composer
def compose_reply(intent, ctx):
    lines, actions = [], []
    risk = ctx.get("risk")
    pol, hos = ctx.get("police") or [], ctx.get("hospital") or []
    no_loc = ctx.get("location_status") == "not_shared"
    if intent == "emergency":
        lines = ["**Call 112 now if you can.** Move toward people and light."]
        lines += _tip(ctx)
        if pol:
            lines.append("Nearest police: " + _fmt_res(pol[0]))
        actions = ["call_112"]
    elif intent in ("followed", "unsafe"):
        lines = _tip(ctx) or ["Head for a busy, well-lit place and call someone you trust."]
        rl = _risk_line(risk)
        if rl:
            lines.append(rl)
        if pol:
            lines.append("Nearest police station: " + _fmt_res(pol[0]))
        lines.append("Tap **SOS** if it escalates - your contacts get your location.")
        actions = ["offer_sos", "start_checkin", "start_journey"]
    elif intent == "travel_alone":
        lines = _tip(ctx) or ["Plan your route and tell someone your arrival time."]
        lines.append("I can compare routes by predicted risk, and a Follow-Me journey or check-in timer alerts your "
                     "contacts if you stop responding.")
        actions = ["open_planner", "start_checkin"]
    elif intent == "safe_place":
        places = (pol[:2] + hos[:2]) if not no_loc else []
        if places:
            lines = ["Closest staffed places that are usually open:"] + [
                ("👮 " if p["type"] == "police" else "🏥 ") + _fmt_res(p) for p in places]
        else:
            lines = ["Share your location so I can find the nearest police station or hospital."]
        lines += _tip(ctx)
        actions = ["open_risk_map"]
    elif intent in ("risk_here", "explain_risk"):
        if not risk:
            lines = ["Turn on location sharing (or set your location on the map) so I can assess your area."]
        elif risk.get("status") != "ok":
            lines = [risk.get("message", "Insufficient Data.")]
        else:
            lines = [_risk_line(risk)]
            h = risk["historical"]
            lines.append(f"Historical records within {int(h['radius_km'] * 1000)} m: {h['verified']} verified, "
                         f"{h['unverified']} unverified.")
            if intent == "explain_risk" or risk["prediction"]["level"] in ("High", "Critical"):
                lines.append("Main factors: " + "; ".join(
                    f"{e['label']} ({e['value']}, {e['direction']})" for e in risk["explanation"][:3]))
            lines += risk["advice"][:2]
        actions = ["open_risk_map"]
    elif intent == "route":
        lines = ["Open **Journey** and pick a destination - I'll compare route options by predicted risk, distance "
                 "and time, flag high-risk stretches and explain the recommendation. No route can be guaranteed safe."]
        actions = ["open_planner"]
    elif intent == "police":
        lines = (["Nearest police stations:"] + [_fmt_res(r) for r in pol[:3]]) if pol else \
            ["I couldn't find a police station near your location - call 112 / 100."]
        lines += _tip(ctx)
    elif intent == "hospital":
        lines = (["Nearest hospitals:"] + [_fmt_res(r) for r in hos[:3]]) if hos else ["Call 108 for an ambulance."]
        lines += _tip(ctx)
        lines.append("Ambulance: 108")
    elif intent == "helpline":
        lines = ["Emergency helplines (India):"] + [f"{h['name']}: **{h['number']}**" for h in HELPLINES]
    elif intent == "share":
        lines = _tip(ctx) or []
        actions = ["start_journey"]
    elif intent == "checkin":
        lines = _tip(ctx) or []
        actions = ["start_checkin"]
    elif intent == "domestic":
        lines = ["You don't deserve this, and help is available."] + (_tip(ctx, 2) or [])
        lines.append("Women Helpline (domestic abuse): **181** · Emergency: **112**. A Protection Officer can help you "
                     "file a Domestic Incident Report under the PWDV Act.")
        actions = ["offer_sos", "call_112"]
    elif intent == "cyber":
        lines = _tip(ctx, 2) or ["Don't delete anything - take screenshots with dates and URLs."]
        lines.append("Report at **cybercrime.gov.in** or call the Cyber Crime Helpline **1930**.")
    elif intent in ("cab", "harassment", "tips"):
        lines = _tip(ctx, 2) or ["Prefer busy, well-lit roads and keep someone informed of your plans."]
    elif intent == "greeting":
        lines = ["Hi, I'm Aura, your safety companion. Try 'Is my current location safe?', 'Find a safe place "
                 "nearby' or 'Someone is following me'. In an emergency press SOS or call 112."]
    else:
        lines = _tip(ctx) or ["I'm not sure I understood. Ask about the risk around you, safer routes, nearby "
                              "police or hospitals - or press SOS in an emergency."]
    if no_loc and intent in ("followed", "unsafe", "safe_place", "risk_here", "police", "hospital"):
        lines.append("_Location isn't shared, so I can't use nearby places or local risk._")
    return "\n".join(x for x in lines if x), actions


# ================================================================ 4. LLM generation (optional)
def llm_reply(message, history, intent, ctx, draft):
    """Compatibility wrapper; provider selection happens in llm_provider."""
    return generate_reply(message, history, intent, ctx, draft)


# ================================================================ 5. conversations
def _conv(con, cid, uid):
    c = row(con.execute("SELECT * FROM assistant_conversations WHERE id=? AND user_id=?", (cid, uid)).fetchone())
    if not c:
        raise HTTPException(404, "Conversation not found")
    return c


def _messages(con, cid, limit=200):
    out = rows(con.execute("SELECT id, role, content, meta_json, created_at FROM assistant_messages"
                           " WHERE conversation_id=? ORDER BY id DESC LIMIT ?", (cid, limit)).fetchall())[::-1]
    for m in out:
        m["meta"] = jload(m.pop("meta_json"))
    return out


def _save(con, cid, role, content, meta=None):
    con.execute("INSERT INTO assistant_messages(conversation_id, role, content, meta_json, created_at) VALUES (?,?,?,?,?)",
                (cid, role, content, json.dumps(meta, default=str) if meta else None, now_iso()))
    con.execute("UPDATE assistant_conversations SET updated_at=? WHERE id=?", (now_iso(), cid))


@router.get("/conversations")
def list_conversations(user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute(
            "SELECT c.id, c.title, c.created_at, c.updated_at, (SELECT COUNT(*) FROM assistant_messages m"
            " WHERE m.conversation_id=c.id) AS messages FROM assistant_conversations c WHERE c.user_id=?"
            " ORDER BY c.updated_at DESC LIMIT 100", (user["id"],)).fetchall())


@router.get("/conversations/{cid}")
def get_conversation(cid: int, user=Depends(current_user)):
    with get_db() as con:
        c = _conv(con, cid, user["id"])
        c["messages"] = _messages(con, cid)
        return c


@router.delete("/conversations/{cid}", status_code=204)
def delete_conversation(cid: int, user=Depends(current_user)):
    with get_db() as con:
        _conv(con, cid, user["id"])
        con.execute("DELETE FROM assistant_conversations WHERE id=?", (cid,))


@router.delete("/conversations", status_code=204)
def delete_all_conversations(user=Depends(current_user)):
    with get_db() as con:
        con.execute("DELETE FROM assistant_conversations WHERE user_id=?", (user["id"],))


@router.get("/resources")
def resources(q: str = Query("", max_length=200), lat: float | None = Query(None, ge=-90, le=90),
              lon: float | None = Query(None, ge=-180, le=180), user=Depends(current_user)):
    """Retrieval endpoint: matching knowledge-base guidance + nearby emergency resources + helplines."""
    eng = engine()
    docs = kb().search(q, k=5, min_score=0.03) if q else [
        {"id": d["id"], "title": d["title"], "text": d["text"], "score": None} for d in kb().docs]
    out = {"query": q, "documents": docs, "helplines": HELPLINES, "kb": kb().meta,
           "status": "ok" if docs else "no_match"}
    if lat is not None and lon is not None:
        out["nearby"] = {k: eng.nearby(lat, lon, k, 5, 5) for k in ("police", "hospital", "fire_station")}
        out["resource_source"] = eng.resources_meta["source"]
    return out


class WorkflowIn(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    lat: float | None = None
    lon: float | None = None


@router.get("/intelligence")
def intelligence(user=Depends(current_user)):
    """Operational status for the integrated RAG/NLP/agent layer; no secrets."""
    return {"rag": rag_index().status(), "nlp": nlp().status(), "nlp_evaluation": evaluate_nlp(classify),
            "retrieval": evaluate_retrieval(),
            "agents": {"workflow": "aura-safety-v1", **graph_status(),
                       "human_approval_required_for": ["emergency_support"]}}


@router.post("/reindex")
def reindex(user=Depends(current_user)):
    """Re-index the curated local knowledge base after a reviewed document update."""
    return {"status": "ok", "index": rag_index().reindex()}


@router.get("/retrieval-evaluation")
def retrieval_evaluation(user=Depends(current_user)):
    return evaluate_retrieval()


@router.post("/workflow")
def workflow(body: WorkflowIn, user=Depends(current_user)):
    """Run the advisory graph. It never performs an emergency action."""
    intent, confidence = classify(body.query)
    ctx = retrieve_context(body.query, (intent, confidence), body.lat, body.lon)
    result = run_workflow(body.query, context=ctx, risk=ctx.get("risk"))
    result["nlp"] = nlp().analyze(body.query, classify)
    return result


@router.post("/chat")
def chat(body: ChatIn, user=Depends(current_user)):
    text = body.message.strip()
    with get_db() as con:
        u = fresh_user(con, user["id"])
        if body.conversation_id:
            conv = _conv(con, body.conversation_id, user["id"])
            history = [{"role": m["role"], "content": m["content"]} for m in _messages(con, conv["id"], 12)]
        else:
            title = (text[:60] + "…") if len(text) > 60 else text
            cur = con.execute("INSERT INTO assistant_conversations(user_id, title, created_at, updated_at)"
                              " VALUES (?,?,?,?)", (user["id"], title, now_iso(), now_iso()))
            conv = {"id": cur.lastrowid, "title": title}
            history = body.history[-8:] if body.history else []
        cid = conv["id"]

        # ---- 1. discreet safe phrase -----------------------------------------------------
        phrase = (u.get("safe_phrase") or "").strip().lower()
        if phrase and phrase in text.lower():
            create_emergency(con, u, body.lat, body.lon, None, "safe_phrase", None, None, True)
            reply = "Sure - I'll look that up and get back to you shortly."
            meta = {"intent": "general", "confidence": 1.0, "actions": [], "engine": "built-in NLP", "sources": []}
            _save(con, cid, "user", text)
            _save(con, cid, "assistant", reply, meta)
            # The response looks ordinary on screen; `discreet` lets the app avoid any visible alert.
            return {"conversation_id": cid, "reply": reply, **meta, "discreet": True}

        # ---- 2-3. understand + retrieve -------------------------------------------------
        intent, conf = classify(text)
        ctx = retrieve_context(text, (intent, conf), body.lat, body.lon)

        # ---- 4. escalation ------------------------------------------------------------
        sos = None
        if intent == "emergency":
            sos = create_emergency(con, u, body.lat, body.lon, None, "assistant")
        reply, actions = compose_reply(intent, ctx)
        # low confidence on both understanding and retrieval -> ask instead of guessing
        suggestions = []
        top = ctx["retrieved"][0]["score"] if ctx["retrieved"] else 0.0
        if not sos and intent not in ("emergency", "greeting") and conf < 0.3 and top < 0.15:
            suggestions = [d["title"] for d in kb().search(text, k=3, min_score=0.02)] or \
                ["Feeling unsafe right now", "If you think someone is following you", "Emergency helplines in India"]
            reply = ("I'm not completely sure what you need. Did you mean one of these? Tap one, or describe it in "
                     "other words. In an emergency press **SOS** or call **112**.")
            actions = ["clarify"]
        if sos:
            reply = (f"🚨 Emergency alert created. Trusted contacts: {sos['delivery_text']}.\n" + reply)
            actions = ["sos_sent"] + actions

        workflow = run_workflow(text, context=ctx, risk=ctx.get("risk"))
        ctx["agent_workflow"] = {"workflow": workflow["workflow"], "implementation": workflow["implementation"],
                                  "nodes": workflow["nodes"], "requires_human_approval": workflow["requires_human_approval"]}
        nlp_analysis = nlp().analyze(text, classify)

        # ---- 5. generation ---------------------------------------------------------------
        llm, llm_status = llm_reply(text, history, intent, ctx, (reply, actions))
        engine_used = "built-in NLP"
        if llm:
            reply, engine_used = llm, ("nvidia" if llm_status == "ok:nvidia" else "claude")
            if sos:                       # never let generated text hide the real SOS outcome
                reply = f"🚨 Emergency alert created. Trusted contacts: {sos['delivery_text']}.\n{reply}"

        risk = ctx.get("risk")
        meta = {
            "intent": intent, "confidence": conf, "actions": actions, "engine": engine_used, "llm_status": llm_status,
            "sources": [{"id": d["id"], "title": d["title"], "score": d["score"]} for d in ctx["retrieved"]],
            "retrieval_status": ctx["retrieval_status"], "suggestions": suggestions,
            "risk": ({"status": risk["status"], "level": risk.get("prediction", {}).get("level"),
                      "score": risk.get("prediction", {}).get("score")} if risk else None),
            "resources": (ctx.get("police") or [])[:2] + (ctx.get("hospital") or [])[:2],
            "emergency": ({"event_id": sos["event_id"], "delivery": sos["delivery"]} if sos else None),
            "rag": {"backend": ctx["rag"].get("backend"), "status": ctx["rag"].get("status"),
                    "latency_ms": ctx["rag"].get("latency_ms"),
                    "sources": [{"id": x["id"], "title": x["title"], "source": x["source"], "score": x["score"]}
                                for x in ctx["rag"].get("results", [])]},
            "nlp": nlp_analysis,
            "agents": {"nodes": workflow["nodes"], "requires_human_approval": workflow["requires_human_approval"]},
        }
        _save(con, cid, "user", text)
        _save(con, cid, "assistant", reply, meta)
        return {"conversation_id": cid, "reply": reply, **meta}
