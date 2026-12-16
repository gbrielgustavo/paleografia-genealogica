import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from config import (
    DEFAULT_RESOLVE_MODEL,
    extract_age_years,
    extract_year,
    normalize_name_key,
    strip_parenthetical_qualifiers,
)
from llm_client import call_structured_llm
from step3_graph_and_export import (
    build_final_graph,
    export_diff_report,
    export_gedcom,
    export_interactive_html,
    export_revisao_humana,
    extract_mentions_index,
)

INTRA_RESOLVE_SCHEMA = {
    "type": "object",
    "properties": {
        "clusters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "local_person_id": {"type": "string"},
                    "canonical_name": {"type": "string"},
                    "known_aliases": {"type": "array", "items": {"type": "string"}},
                    "sex": {"type": "string", "enum": ["M", "F", "desconhecido"]},
                    "member_mention_ids": {"type": "array", "items": {"type": "string"}},
                    "merge_confidence": {"type": "integer"},
                    "merge_rationale": {"type": "string"},
                    "needs_human_review": {"type": "boolean"},
                    "review_note": {"type": "string"},
                },
                "required": [
                    "local_person_id", "canonical_name", "known_aliases", "sex",
                    "member_mention_ids", "merge_confidence", "merge_rationale",
                    "needs_human_review", "review_note",
                ],
            },
        }
    },
    "required": ["clusters"],
}

CROSS_RESOLVE_SCHEMA = {
    "type": "object",
    "properties": {
        "cross_inventory_merges": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "canonical_name": {"type": "string"},
                    "person_ids_to_merge": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "integer"},
                    "rationale": {"type": "string"},
                    "needs_human_review": {"type": "boolean"},
                },
                "required": ["canonical_name", "person_ids_to_merge", "confidence", "rationale", "needs_human_review"],
            },
        },
        "hypothetical_links": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject_person_id": {"type": "string"},
                    "relation_type": {"type": "string"},
                    "object_person_id": {"type": "string"},
                    "confidence": {"type": "integer"},
                    "rationale": {"type": "string"},
                },
                "required": ["subject_person_id", "relation_type", "object_person_id", "confidence", "rationale"],
            },
        },
        "general_genealogy_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["cross_inventory_merges", "hypothetical_links", "general_genealogy_notes"],
}

SPLIT_CLUSTER_SCHEMA = {
    "type": "object",
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "original_temp_id": {"type": "string"},
                    "action": {"type": "string", "enum": ["keep_as_is", "split"]},
                    "resulting_clusters": INTRA_RESOLVE_SCHEMA["properties"]["clusters"],
                },
                "required": ["original_temp_id", "action", "resulting_clusters"],
            },
        }
    },
    "required": ["decisions"],
}

ACTIVE_EVENT_TYPES = {
    "nascimento", "batismo", "crisma", "casamento",
    "separacao_divorcio", "moradia_residencia", "mudanca_ausencia", "emancipacao_tutela",
}


def load_raw_docs(output_dir: Path) -> list[dict]:
    docs = []
    for jp in sorted(output_dir.glob("*/*_genealogia_raw.json")):
        docs.append(json.loads(jp.read_text(encoding="utf-8")))
    if not docs:
        raise RuntimeError(f"Nenhum *_genealogia_raw.json encontrado em {output_dir}")
    return docs


def resolve_intra_doc(provider: str, model: str, gemini_client, openrouter_key, doc_summary: dict, context: str) -> tuple[list[dict], float]:
    mentions_list = doc_summary["mentions"]
    if not mentions_list:
        return [], 0.0
    prompt = f"""Você é um genealogista especialista em documentos históricos ({context}).
Abaixo estão todas as menções de família/herdeiros extraídas do documento **{doc_summary['pdf']}** (em janelas sobrepostas).
Agrupe as menções referentes à **MESMA pessoa física** neste documento.

REGRAS:
1. TODAS as `id` devem aparecer em exatamente UM cluster (`member_mention_ids`).
2. NÃO funda homônimos geracionais (ex.: pai e filho com o mesmo nome). Nomeie claramente (ex.: `"Fulano (pai)"` vs `"Fulano (filho)"`).
3. Resolva papéis anônimos (ex.: `"viúva inventariante"`) apenas quando inequívocos; se houver dúvida, marque `needs_human_review = true`.
4. Se houver dúvida entre grafias/nomes de batismo/trechos rasgados, reduza `merge_confidence` (<= 65) e marque `needs_human_review = true`.

Menções ({len(mentions_list)}):
{json.dumps(mentions_list, ensure_ascii=False)}"""

    data, cost = call_structured_llm(provider, model, prompt, INTRA_RESOLVE_SCHEMA, "intra_resolve", "LOW", gemini_client, openrouter_key)
    clusters = data.get("clusters", [])
    assigned = {mid for c in clusters for mid in c.get("member_mention_ids", [])}
    idx = 1
    for m in mentions_list:
        if m["id"] not in assigned:
            clusters.append({
                "local_person_id": f"AUTO_{idx}",
                "canonical_name": m["name_norm"] or m["name_lit"],
                "known_aliases": m.get("aliases", []),
                "sex": m.get("sex", "desconhecido"),
                "member_mention_ids": [m["id"]],
                "merge_confidence": 50,
                "merge_rationale": "Cluster unitário de segurança.",
                "needs_human_review": True,
                "review_note": "Verificar manualmente se corresponde a outra pessoa do documento.",
            })
            idx += 1
    return clusters, cost


def build_enriched_per_doc_people(docs: list[dict], intra_by_slug: dict[str, list[dict]]) -> list[dict]:
    m_to_temp, temp_name = {}, {}
    for slug, cls in intra_by_slug.items():
        for cl in cls:
            tid = f"{slug}__{cl['local_person_id']}"
            temp_name[tid] = cl["canonical_name"]
            for mid in cl.get("member_mention_ids", []):
                m_to_temp[mid] = tid

    named_rels, years_by_tid, ages_by_tid, places_by_tid = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set)
    for d in docs:
        slug = d["slug"]
        for w in d.get("windows", []):
            data = w.get("data") or {}
            wid = w["window_id"]
            lmap = {}
            for p in data.get("people", []):
                tid = m_to_temp.get(f"{slug}__{wid}__{p['local_id']}")
                if tid:
                    lmap[p["local_id"]] = tid
                    if p.get("age_text"):
                        ages_by_tid[tid].add(p["age_text"])
            for u in data.get("unions", []):
                t1, t2 = lmap.get(u.get("partner1_id", "")), lmap.get(u.get("partner2_id", ""))
                if t1 and t2 and t1 != t2:
                    named_rels[t1].add(f"conjuge:{temp_name[t2]}")
                    named_rels[t2].add(f"conjuge:{temp_name[t1]}")
            for r in data.get("relations", []):
                ts, to = lmap.get(r.get("subject_id", "")), lmap.get(r.get("object_id", ""))
                if ts and to and ts != to:
                    named_rels[ts].add(f"{r['relation_type']}:{temp_name[to]}")
                    named_rels[to].add(f"inv({r['relation_type']}):{temp_name[ts]}")
            for e in data.get("events", []):
                y = extract_year(e.get("date_iso_or_approx") or e.get("date_literal"))
                loc = (e.get("location") or {}).get("vila_cidade") or (e.get("location") or {}).get("local_literal", "")
                for pid in e.get("person_ids", []):
                    tid = lmap.get(pid)
                    if tid:
                        if y:
                            years_by_tid[tid].add(f"{e['event_type']}:{y}")
                        if loc:
                            places_by_tid[tid].add(loc[:45])

    out = []
    for slug, cls in intra_by_slug.items():
        items = [
            {
                "person_id": f"{slug}__{cl['local_person_id']}",
                "name": cl["canonical_name"],
                "aliases": cl.get("known_aliases", [])[:5],
                "sex": cl.get("sex"),
                "ages": sorted(ages_by_tid[f"{slug}__{cl['local_person_id']}"])[:4],
                "dated_events": sorted(years_by_tid[f"{slug}__{cl['local_person_id']}"])[:6],
                "places": sorted(places_by_tid[f"{slug}__{cl['local_person_id']}"])[:3],
                "family_links": sorted(named_rels[f"{slug}__{cl['local_person_id']}"])[:10],
            }
            for cl in cls
        ]
        out.append({"slug": slug, "people": items})
    return out


def resolve_cross_docs(provider: str, model: str, gemini_client, openrouter_key, per_doc_people: list[dict], context: str) -> tuple[dict, float]:
    prompt = f"""Você é um genealogista especialista em documentos históricos ({context}).
Abaixo estão as pessoas consolidadas em cada documento (com relações nomeadas, datas, idades e locais).

Identifique:
1. `cross_inventory_merges`: Pessoas que são EXATAMENTE A MESMA PESSOA FÍSICA em 2+ documentos. NÃO funda homônimos de gerações distintas nem se houver conflito de pais/cônjuges/localidade incompatível.
2. `hypothetical_links`: Ligações prováveis ou hipotéticas entre documentos (elos faltantes, parentesco colateral, possível homônimo), com `confidence` de 15 a 75 e justificativa.
3. `general_genealogy_notes`: Síntese das conexões entre os documentos, múltiplos casamentos, filhos fora do casamento e possíveis documentos mistos/apensados.

Dados:
{json.dumps(per_doc_people, ensure_ascii=False)}"""
    return call_structured_llm(provider, model, prompt, CROSS_RESOLVE_SCHEMA, "cross_resolve", "MEDIUM", gemini_client, openrouter_key)


def audit_chronology_and_topology(graph: dict, docs: list[dict], mentions: dict, intra_clusters: dict[str, list[dict]], check_topology: bool = False) -> list[dict]:
    findings = []
    ind_by_id = {p["id"]: p for p in graph["people"]}
    children_of, parents_of = defaultdict(list), defaultdict(list)
    for r in graph["relations"]:
        if r["confidence"] < 40:
            continue
        if r["relation_type"] == "filho_de":
            children_of[r["object_id"]].append(r["subject_id"])
            parents_of[r["subject_id"]].append(r["object_id"])
        elif r["relation_type"] == "pai_mae_de":
            children_of[r["subject_id"]].append(r["object_id"])
            parents_of[r["object_id"]].append(r["subject_id"])

    def est_birth(p: dict) -> int | None:
        for ev in p.get("events", []):
            if ev["event_type"] in ("nascimento", "batismo"):
                y = extract_year(ev.get("date_iso_or_approx") or ev.get("date_literal"))
                if y:
                    return y
        ages = [a for a in (extract_age_years(x) for x in p.get("ages_observed", [])) if a is not None]
        ys = [y for y in (extract_year(e.get("date_iso_or_approx") or e.get("date_literal")) for e in p.get("events", [])) if y]
        return (min(ys) - ages[0]) if (ages and ys) else None

    for p in graph["people"]:
        pid = p["id"]
        deaths = [extract_year(e.get("date_iso_or_approx") or e.get("date_literal")) for e in p.get("events", []) if e["event_type"] == "obito"]
        deaths = sorted(y for y in deaths if y)
        actives = [(extract_year(e.get("date_iso_or_approx") or e.get("date_literal")), e["event_type"]) for e in p.get("events", []) if e["event_type"] in ACTIVE_EVENT_TYPES]
        actives = [(y, t) for y, t in actives if y]
        if len(deaths) >= 2 and deaths[-1] - deaths[0] > 2:
            findings.append({"severity": "ALTA", "type": "multiplos_obitos", "person_id": pid, "person_name": p["canonical_name"], "detail": f"Óbitos conflitantes: {deaths}"})
        if deaths and actives:
            post = [(y, t) for y, t in actives if y > deaths[0] + 1]
            if post:
                findings.append({"severity": "ALTA", "type": "evento_ativo_pos_obito", "person_id": pid, "person_name": p["canonical_name"], "detail": f"Óbito em {deaths[0]}, eventos ativos posteriores: {post[:4]}"})
        if len(actives) >= 2:
            ys = sorted(y for y, _ in actives)
            if ys[-1] - ys[0] > 95:
                findings.append({"severity": "ALTA", "type": "amplitude_ativa_implausivel", "person_id": pid, "person_name": p["canonical_name"], "detail": f"Eventos ativos de {ys[0]} a {ys[-1]} ({ys[-1]-ys[0]} anos)."})
        for rn in p.get("review_notes", []):
            if "homonim" in rn.lower() or "homônim" in rn.lower():
                findings.append({"severity": "MEDIA", "type": "alerta_homonimo", "person_id": pid, "person_name": p["canonical_name"], "detail": rn})

    for par_id, ch_ids in children_of.items():
        par = ind_by_id.get(par_id)
        pb = est_birth(par) if par else None
        if not pb:
            continue
        for cid in set(ch_ids):
            ch = ind_by_id.get(cid)
            cb = est_birth(ch) if ch else None
            if cb and (cb - pb < 13 or cb - pb > 75):
                findings.append({"severity": "ALTA", "type": "paradoxo_pai_filho", "person_id": par_id, "person_name": f"{par['canonical_name']} -> {ch['canonical_name']}", "detail": f"Nasc. est. pai ~{pb} vs filho ~{cb}."})

    if check_topology:
        for cid, pids in parents_of.items():
            ch = ind_by_id.get(cid)
            if not ch:
                continue
            uniq = {p for p in pids if p in ind_by_id}
            mp = [ind_by_id[p]["canonical_name"] for p in uniq if ind_by_id[p]["sex"] == "M"]
            fp = [ind_by_id[p]["canonical_name"] for p in uniq if ind_by_id[p]["sex"] == "F"]
            if len(mp) >= 2:
                findings.append({"severity": "ALTA", "type": "conflito_multiplos_pais_M", "person_id": cid, "person_name": ch["canonical_name"], "detail": f"Múltiplos pais masculinos: {mp}"})
            if len(fp) >= 2:
                findings.append({"severity": "ALTA", "type": "conflito_multiplas_maes_F", "person_id": cid, "person_name": ch["canonical_name"], "detail": f"Múltiplas mães femininas: {fp}"})

        # Detector generico de salto de comarca/cidade por pagina (sem nomes fixos!)
        page_places = defaultdict(set)
        for d in docs:
            slug = d["slug"]
            for w in d.get("windows", []):
                for e in (w.get("data") or {}).get("events", []):
                    loc = e.get("location") or {}
                    place = normalize_name_key(loc.get("comarca") or loc.get("vila_cidade") or "")
                    pg = (e.get("evidence") or {}).get("page")
                    if place and pg:
                        page_places[(slug, int(pg))].add(place)

        for slug, cls in intra_clusters.items():
            for cl in cls:
                places = set()
                for mid in cl.get("member_mention_ids", []):
                    m = mentions.get(mid)
                    if not m:
                        continue
                    pg = (m.get("evidence") or {}).get("page")
                    if pg:
                        places.update(page_places.get((slug, int(pg)), set()))
                # Se houver >1 comarca/cidade completamente distinta (sem sobreposicao de tokens)
                if len(places) >= 2:
                    tokens_list = [set(pl.split()) - {"de", "da", "do", "dos", "das", "vila", "cidade", "comarca", "nossa", "senhora"} for pl in places]
                    disjoint = any(not (tokens_list[i] & tokens_list[j]) for i in range(len(tokens_list)) for j in range(i + 1, len(tokens_list)))
                    if disjoint:
                        findings.append({"severity": "MEDIA", "type": "salto_localidade_no_cluster", "person_id": f"{slug}__{cl['local_person_id']}", "person_name": cl["canonical_name"], "detail": f"Menções em localidades distintas na granularidade de página: {sorted(places)}"})

    return findings


def split_flagged_clusters(provider: str, model: str, gemini_client, openrouter_key, docs: list[dict], mentions: dict, intra: dict[str, list[dict]], flagged_by_tid: dict[str, list[str]], mode_label: str) -> tuple[dict[str, list[dict]], list[str], float]:
    updated = {k: list(v) for k, v in intra.items()}
    split_notes, total_cost = [], 0.0
    by_slug = defaultdict(list)
    for tid, reasons in flagged_by_tid.items():
        by_slug[tid.split("__", 1)[0]].append((tid, " | ".join(dict.fromkeys(reasons))))

    for slug, items in by_slug.items():
        cl_by_tid = {f"{slug}__{c['local_person_id']}": c for c in updated.get(slug, [])}
        payload_items = []
        for tid, reason in items:
            cl = cl_by_tid.get(tid)
            if not cl:
                continue
            mdets = []
            for mid in cl.get("member_mention_ids", []):
                m = mentions.get(mid)
                if not m:
                    continue
                mdets.append({
                    "id": mid,
                    "page": (m.get("evidence") or {}).get("page"),
                    "name_lit": m["name_literal"],
                    "roles": m.get("roles", []),
                    "events": [f"{e['event_type']}:{e.get('date_iso_or_approx') or e.get('date_literal','')}:{(e.get('location') or {}).get('local_literal','')[:35]}" for e in m.get("linked_events", [])[:4]],
                    "quote": (m.get("evidence") or {}).get("quote", ""),
                })
            payload_items.append({"original_temp_id": tid, "canonical_name": cl["canonical_name"], "audit_warning": reason, "mentions": mdets})

        if not payload_items:
            continue
        prompt = f"""Você é um genealogista auditor ({mode_label}).
Os clusters abaixo do documento `{slug}` receberam alertas de possível mistura de homônimos, conflito cronológico, conflito parental ou salto de localidade/processo.
Decida `keep_as_is` (se for a mesma pessoa) ou `split` (se houver pessoas/processos diferentes misturados), mantendo TODAS as `id` originais sem omitir nenhuma.

Clusters:
{json.dumps(payload_items, ensure_ascii=False)}"""
        res, cost = call_structured_llm(provider, model, prompt, SPLIT_CLUSTER_SCHEMA, "split_clusters", "MEDIUM", gemini_client, openrouter_key)
        total_cost += cost
        for dec in res.get("decisions", []):
            orig_tid = dec["original_temp_id"]
            orig_cl = cl_by_tid.get(orig_tid)
            if not orig_cl or dec["action"] != "split" or len(dec.get("resulting_clusters", [])) < 2:
                continue
            orig_mids = set(orig_cl.get("member_mention_ids", []))
            new_cls = dec["resulting_clusters"]
            assigned = set()
            for nc in new_cls:
                nc["member_mention_ids"] = [m for m in nc["member_mention_ids"] if m in orig_mids]
                assigned.update(nc["member_mention_ids"])
            missing = sorted(orig_mids - assigned)
            if missing:
                new_cls[0]["member_mention_ids"].extend(missing)
            new_cls = [nc for nc in new_cls if nc["member_mention_ids"]]
            if len(new_cls) >= 2:
                updated[slug] = [c for c in updated[slug] if f"{slug}__{c['local_person_id']}" != orig_tid] + new_cls
                split_notes.append(f"SPLIT `{orig_tid}` ({orig_cl['canonical_name']}) -> {[nc['canonical_name'] for nc in new_cls]}")
    return updated, split_notes, total_cost


def apply_parental_merge_guard(docs: list[dict], intra: dict[str, list[dict]], cross_res: dict) -> tuple[dict, list[str]]:
    m_to_tid, tid_to_name = {}, {}
    for slug, cls in intra.items():
        for cl in cls:
            tid = f"{slug}__{cl['local_person_id']}"
            tid_to_name[tid] = cl["canonical_name"]
            for mid in cl.get("member_mention_ids", []):
                m_to_tid[mid] = tid

    uf = {}
    for mrg in cross_res.get("cross_inventory_merges", []):
        pids = [p for p in mrg.get("person_ids_to_merge", []) if p in tid_to_name]
        if len(pids) >= 2:
            for p in pids:
                uf[p] = pids[0]

    def sig(ptid: str) -> str:
        return f"MERGED:{uf[ptid]}" if ptid in uf else f"CORE:{strip_parenthetical_qualifiers(tid_to_name.get(ptid, ''))}"

    parents_of = defaultdict(lambda: {"M": set(), "F": set()})
    for d in docs:
        slug = d["slug"]
        for w in d.get("windows", []):
            data = w.get("data") or {}
            wid = w["window_id"]
            lmap = {p["local_id"]: (m_to_tid.get(f"{slug}__{wid}__{p['local_id']}"), p) for p in data.get("people", [])}
            for r in data.get("relations", []):
                if r.get("relation_type") == "filho_de":
                    ct, _ = lmap.get(r.get("subject_id", ""), (None, None))
                    pt, po = lmap.get(r.get("object_id", ""), (None, None))
                elif r.get("relation_type") == "pai_mae_de":
                    pt, po = lmap.get(r.get("subject_id", ""), (None, None))
                    ct, _ = lmap.get(r.get("object_id", ""), (None, None))
                else:
                    continue
                if ct and pt and po and po.get("sex") in ("M", "F"):
                    parents_of[ct][po["sex"]].add(sig(pt))

    kept, blocked_notes = [], []
    hyps = list(cross_res.get("hypothetical_links", []))
    for mrg in cross_res.get("cross_inventory_merges", []):
        pids = [p for p in mrg.get("person_ids_to_merge", []) if p in tid_to_name]
        conflict = False
        for sx in ("M", "F"):
            pnames = {s for tid in pids for s in parents_of[tid][sx]}
            if len(pnames) >= 2:
                conflict = True
                blocked_notes.append(f"Merge bloqueado `{mrg['canonical_name']}` por pais ({sx}) distintos: {sorted(pnames)}")
                break
        if conflict:
            for other in pids[1:]:
                hyps.append({"subject_person_id": pids[0], "relation_type": "possivel_mesma_pessoa", "object_person_id": other, "confidence": 45, "rationale": f"Bloqueado por conflito parental ({mrg.get('rationale','')})."})
        else:
            kept.append(mrg)
    out = dict(cross_res)
    out["cross_inventory_merges"] = kept
    out["hypothetical_links"] = hyps
    return out, blocked_notes


def generic_family_signature_remerge(docs: list[dict], intra: dict[str, list[dict]], cross_res: dict) -> tuple[dict[str, list[dict]], dict, list[str]]:
    """
    Regra genérica de assinatura familiar (sem nomes fixos):
    Se dois clusters do mesmo sexo e mesmo documento têm mesmo primeiro nome, alta similaridade de sobrenome
    e compartilham >= 2 filhos (ou pai + >= 2 irmãos), re-une como variantes paleográficas do mesmo indivíduo.
    """
    notes = []
    updated = {k: list(v) for k, v in intra.items()}
    # Mapear mention -> tid e relacoes filho_de por tid
    for slug, cls in list(updated.items()):
        tid_children = defaultdict(set)
        tid_parents = defaultdict(set)
        m_to_lid = {mid: c["local_person_id"] for c in cls for mid in c.get("member_mention_ids", [])}
        doc = next((d for d in docs if d["slug"] == slug), None)
        if not doc:
            continue
        for w in doc.get("windows", []):
            data = w.get("data") or {}
            wid = w["window_id"]
            l2lid = {p["local_id"]: m_to_lid.get(f"{slug}__{wid}__{p['local_id']}") for p in data.get("people", [])}
            for r in data.get("relations", []):
                if r.get("relation_type") == "filho_de":
                    cl_id, pl_id = l2lid.get(r.get("subject_id", "")), l2lid.get(r.get("object_id", ""))
                    if cl_id and pl_id:
                        tid_children[pl_id].add(cl_id)
                        tid_parents[cl_id].add(pl_id)

        # Procurar pares com mesmo prenome + sexo + >=2 filhos em comum (ou >=2 irmaos + mesmo pai)
        merged_away = set()
        for i in range(len(cls)):
            c1 = cls[i]
            l1 = c1["local_person_id"]
            if l1 in merged_away:
                continue
            k1 = strip_parenthetical_qualifiers(c1["canonical_name"]).split()
            if not k1:
                continue
            for j in range(i + 1, len(cls)):
                c2 = cls[j]
                l2 = c2["local_person_id"]
                if l2 in merged_away or c1.get("sex") != c2.get("sex"):
                    continue
                k2 = strip_parenthetical_qualifiers(c2["canonical_name"]).split()
                if not k2 or k1[0] != k2[0]:
                    continue
                shared_ch = len(tid_children[l1] & tid_children[l2])
                shared_pa = len(tid_parents[l1] & tid_parents[l2])
                if (shared_ch >= 2 and len(k1) >= 2 and len(k2) >= 2 and k1[-1] == k2[-1]) or (shared_pa >= 1 and len(c1.get("member_mention_ids", [])) > 0 and len(c2.get("member_mention_ids", [])) == 1 and shared_ch == 0 and any(r in " ".join(c2.get("known_aliases", [])).lower() for r in ["irmao", "irmão"])):
                    # Re-unir c2 em c1
                    c1["member_mention_ids"] = list(dict.fromkeys(c1["member_mention_ids"] + c2["member_mention_ids"]))
                    c1["known_aliases"] = list(dict.fromkeys(c1.get("known_aliases", []) + [c2["canonical_name"]]))
                    merged_away.add(l2)
                    notes.append(f"Assinatura familiar ({slug}): `{c2['canonical_name']}` re-unido a `{c1['canonical_name']}` ({shared_ch} filhos / {shared_pa} pais em comum).")

        if merged_away:
            updated[slug] = [c for c in cls if c["local_person_id"] not in merged_away]
            removed_tids = {f"{slug}__{lid}" for lid in merged_away}
            for mrg in cross_res.get("cross_inventory_merges", []):
                mrg["person_ids_to_merge"] = [p for p in mrg.get("person_ids_to_merge", []) if p not in removed_tids]
            cross_res["hypothetical_links"] = [h for h in cross_res.get("hypothetical_links", []) if h.get("subject_person_id") not in removed_tids and h.get("object_person_id") not in removed_tids]

    return updated, cross_res, notes


def apply_generic_coheir_rule(docs: list[dict], mention_to_ind: dict[str, str], graph: dict) -> tuple[dict, list[str]]:
    ind_by_id = {p["id"]: p for p in graph["people"]}
    existing_filhos = {(r["subject_id"], r["object_id"]) for r in graph["relations"] if r["relation_type"] == "filho_de"}
    has_any_parent = {r["subject_id"] for r in graph["relations"] if r["relation_type"] == "filho_de"}
    blocked = {r["subject_id"] for r in graph["relations"] if r["relation_type"] in ("genro_nora_de", "sogro_de", "tutor_curador_de")}
    for u in graph["unions"]:
        blocked.update([u["partner1_id"], u["partner2_id"]])

    exclude_roles = {"genro", "nora", "conjuge", "cônjuge", "marido", "esposa", "viuva", "viúva", "viuvo", "viúvo", "tutor", "curador", "inventariado", "inventariada", "inventariante", "sogro", "sogra", "padrasto", "madrasta", "escravizado", "credor", "pai", "mae", "mãe"}
    notes = []

    for d in docs:
        slug, pdf_name = d["slug"], d["source_pdf"]
        for w in d.get("windows", []):
            data = w.get("data") or {}
            wid = w["window_id"]
            ppl = {p["local_id"]: p for p in data.get("people", [])}
            parent_pages = defaultdict(set)
            for r in data.get("relations", []):
                if r.get("relation_type") == "filho_de":
                    ml, cl = r.get("object_id"), r.get("subject_id")
                    m_ind = mention_to_ind.get(f"{slug}__{wid}__{ml}")
                    if not m_ind or m_ind not in ind_by_id:
                        continue
                    mo, co = ppl.get(ml, {}), ppl.get(cl, {})
                    if mo.get("is_deceased") or ({x.lower() for x in mo.get("roles", [])} & {"inventariado", "inventariada"}):
                        for pg in ((r.get("evidence") or {}).get("page"), (mo.get("evidence") or {}).get("page"), (co.get("evidence") or {}).get("page")):
                            if pg:
                                parent_pages[m_ind].add(int(pg))
            for lid, p in ppl.items():
                if p.get("role_group") != "familia_herdeiros":
                    continue
                h_ind = mention_to_ind.get(f"{slug}__{wid}__{lid}")
                if not h_ind or h_ind not in ind_by_id or h_ind in has_any_parent or h_ind in blocked:
                    continue
                rlow = {x.lower() for x in p.get("roles", [])}
                if not any("herdeir" in r for r in rlow) or any(ex in r for r in rlow for ex in exclude_roles):
                    continue
                h_pg = int((p.get("evidence") or {}).get("page") or 0)
                cands = [mi for mi, pgs in parent_pages.items() if mi != h_ind and any(abs(h_pg - pg) <= 1 for pg in pgs)]
                if len(cands) != 1 or (h_ind, cands[0]) in existing_filhos:
                    continue
                target_m = cands[0]
                quote = (p.get("evidence") or {}).get("quote") or ""
                graph["relations"].append({
                    "id": f"REL_{len(graph['relations']) + 1:03d}",
                    "subject_id": h_ind,
                    "subject_name": ind_by_id[h_ind]["canonical_name"],
                    "relation_type": "filho_de",
                    "relation_details": ["Coerdeiro na partilha (inferido)"],
                    "object_id": target_m,
                    "object_name": ind_by_id[target_m]["canonical_name"],
                    "confidence": 80,
                    "confidence_tier": "provavel",
                    "evidence_basis": "inferred",
                    "has_ocr_uncertainty": False,
                    "rationale": f"Coerdeiro listado na mesma partilha (pág. {h_pg}) junto a filho declarado de {ind_by_id[target_m]['canonical_name']}.",
                    "is_hypothetical_cross_link": False,
                    "evidences": [{"pdf": pdf_name, "page": h_pg, "quote": quote}] if quote else [],
                })
                existing_filhos.add((h_ind, target_m))
                has_any_parent.add(h_ind)
                notes.append(f"Coerdeiro inferido (80%): `{ind_by_id[h_ind]['canonical_name']}` -> `{ind_by_id[target_m]['canonical_name']}` ({pdf_name} p.{h_pg})")

    graph["stats"]["relations_count"] = len(graph["relations"])
    return graph, notes


def save_pass_bundle(pass_dir: Path, cache: dict, graph: dict, title: str) -> None:
    pass_dir.mkdir(parents=True, exist_ok=True)
    (pass_dir / "resolution_cache.json").write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    (pass_dir / "genealogia.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    export_interactive_html(graph, pass_dir / "arvore_interativa.html", title=title)
    export_revisao_humana(graph, pass_dir / "revisao_humana.md")
    export_gedcom(graph, pass_dir / "genealogia.ged")


def run_passes_step(
    output_dir: Path,
    provider: str,
    model: str,
    gemini_client,
    openrouter_key,
    context: str,
    passes_to_run: list[int],
    only_export: bool = False,
) -> None:
    docs = load_raw_docs(output_dir)
    mentions, doc_summaries = extract_mentions_index(docs)
    print(f"\n[ETAPA 3: PASSES PROGRESSIVOS {passes_to_run}] {len(docs)} docs, {len(mentions)} menções brutas.")

    graphs_by_pass, audits_by_pass = {}, {}

    # ---------------- PASS 1 (Bruto / Maximo Recall) ----------------
    p1_dir = output_dir / "pass_1"
    p1_cache_path = p1_dir / "resolution_cache.json"
    if 1 in passes_to_run:
        cache1 = json.loads(p1_cache_path.read_text(encoding="utf-8")) if p1_cache_path.exists() else {"intra_by_slug": {}, "cost_usd": 0.0}
        if not only_export:
            for ds in doc_summaries:
                if ds["slug"] not in cache1["intra_by_slug"]:
                    cls, c = resolve_intra_doc(provider, model, gemini_client, openrouter_key, ds, context)
                    cache1["intra_by_slug"][ds["slug"]] = cls
                    cache1["cost_usd"] = round(cache1.get("cost_usd", 0.0) + c, 6)
                    p1_dir.mkdir(parents=True, exist_ok=True)
                    p1_cache_path.write_text(json.dumps(cache1, ensure_ascii=False, indent=2), encoding="utf-8")
                    print(f"  [Pass 1 - 2A] {ds['slug']}: {len(ds['mentions'])} -> {len(cls)} (${c:.4f})")
            if not cache1.get("cross_res"):
                per_doc = build_enriched_per_doc_people(docs, cache1["intra_by_slug"])
                cr1, c = resolve_cross_docs(provider, model, gemini_client, openrouter_key, per_doc, context)
                cache1["cross_res"] = cr1
                cache1["cost_usd"] = round(cache1.get("cost_usd", 0.0) + c, 6)
        g1, _ = build_final_graph(docs, mentions, cache1["intra_by_slug"], cache1["cross_res"], split_third_parties_by_era=False)
        save_pass_bundle(p1_dir, cache1, g1, "Pass 1 (Base Bruta) — Árvore Genealógica")
        graphs_by_pass[1] = g1
        audits_by_pass[1] = audit_chronology_and_topology(g1, docs, mentions, cache1["intra_by_slug"], check_topology=False)
        print(f"  [Pass 1 OK] {g1['stats']}")

    # ---------------- PASS 2 (Auditoria Cronológica) ----------------
    p2_dir = output_dir / "pass_2"
    if 2 in passes_to_run:
        c1 = json.loads((p1_dir / "resolution_cache.json").read_text(encoding="utf-8"))
        g1 = graphs_by_pass.get(1) or json.loads((p1_dir / "genealogia.json").read_text(encoding="utf-8"))
        a1 = audits_by_pass.get(1) or audit_chronology_and_topology(g1, docs, mentions, c1["intra_by_slug"], check_topology=False)
        c2_path = p2_dir / "resolution_cache.json"
        if only_export and c2_path.exists():
            c2 = json.loads(c2_path.read_text(encoding="utf-8"))
        else:
            ind_by_name = {p["canonical_name"]: p["id"] for p in g1["people"]}
            flagged_inds = {f["person_id"]: f["detail"] for f in a1 if f["person_id"].startswith("IND_")}
            flagged_tids = defaultdict(list)
            for cm in c1["cross_res"].get("cross_inventory_merges", []):
                iid = ind_by_name.get(cm["canonical_name"])
                if iid in flagged_inds:
                    for tid in cm["person_ids_to_merge"]:
                        flagged_tids[tid].append(flagged_inds[iid])
            for slug, cls in c1["intra_by_slug"].items():
                for cl in cls:
                    iid = ind_by_name.get(cl["canonical_name"])
                    if iid in flagged_inds:
                        flagged_tids[f"{slug}__{cl['local_person_id']}"].append(flagged_inds[iid])
            intra2, split_notes2, scost2 = split_flagged_clusters(provider, model, gemini_client, openrouter_key, docs, mentions, c1["intra_by_slug"], flagged_tids, "Auditoria Cronológica (Pass 2)")
            cr2, xcost2 = resolve_cross_docs(provider, model, gemini_client, openrouter_key, build_enriched_per_doc_people(docs, intra2), context)
            c2 = {"generated_at": datetime.now().isoformat(timespec="seconds"), "cost_usd": round(scost2 + xcost2, 6), "intra_by_slug": intra2, "cross_res": cr2, "notes": split_notes2}
        g2, _ = build_final_graph(docs, mentions, c2["intra_by_slug"], c2["cross_res"], split_third_parties_by_era=True)
        a2 = audit_chronology_and_topology(g2, docs, mentions, c2["intra_by_slug"], check_topology=False)
        save_pass_bundle(p2_dir, c2, g2, "Pass 2 (Auditoria Cronológica) — Árvore Genealógica")
        export_diff_report("Pass 1", "Pass 2", g1, g2, a1, a2, c2.get("notes", []), c2.get("cost_usd", 0.0), p2_dir / "diff_pass1_vs_pass2.md", p2_dir / "diff_pass1_vs_pass2.json")
        graphs_by_pass[2], audits_by_pass[2] = g2, a2
        print(f"  [Pass 2 OK] {g2['stats']}")

    # ---------------- PASS 3 (Travas Topológicas, Comarcas & Anti-Conflito Parental) ----------------
    p3_dir = output_dir / "pass_3"
    if 3 in passes_to_run:
        c2 = json.loads((p2_dir / "resolution_cache.json").read_text(encoding="utf-8"))
        g2 = graphs_by_pass.get(2) or json.loads((p2_dir / "genealogia.json").read_text(encoding="utf-8"))
        a2_topo = audit_chronology_and_topology(g2, docs, mentions, c2["intra_by_slug"], check_topology=True)
        c3_path = p3_dir / "resolution_cache.json"
        if only_export and c3_path.exists():
            c3 = json.loads(c3_path.read_text(encoding="utf-8"))
        else:
            ind_by_name = {p["canonical_name"]: p["id"] for p in g2["people"]}
            flagged_inds = {f["person_id"]: f["detail"] for f in a2_topo if f["type"] in ("conflito_multiplos_pais_M", "conflito_multiplas_maes_F") and f["person_id"].startswith("IND_")}
            flagged_tids = defaultdict(list)
            for cm in c2["cross_res"].get("cross_inventory_merges", []):
                iid = ind_by_name.get(cm["canonical_name"])
                if iid in flagged_inds:
                    for tid in cm["person_ids_to_merge"]:
                        flagged_tids[tid].append(flagged_inds[iid])
            for slug, cls in c2["intra_by_slug"].items():
                for cl in cls:
                    iid = ind_by_name.get(cl["canonical_name"])
                    if iid in flagged_inds:
                        flagged_tids[f"{slug}__{cl['local_person_id']}"].append(flagged_inds[iid])
            for f in a2_topo:
                if f["type"] == "salto_localidade_no_cluster":
                    flagged_tids[f["person_id"]].append(f["detail"])
            intra3, split_notes3, scost3 = split_flagged_clusters(provider, model, gemini_client, openrouter_key, docs, mentions, c2["intra_by_slug"], flagged_tids, "Trava Topológica e Localidade (Pass 3)")
            cr3_raw, xcost3 = resolve_cross_docs(provider, model, gemini_client, openrouter_key, build_enriched_per_doc_people(docs, intra3), context)
            cr3, guard_notes = apply_parental_merge_guard(docs, intra3, cr3_raw)
            c3 = {"generated_at": datetime.now().isoformat(timespec="seconds"), "cost_usd": round(scost3 + xcost3, 6), "intra_by_slug": intra3, "cross_res": cr3, "notes": split_notes3 + guard_notes}
        g3, _ = build_final_graph(docs, mentions, c3["intra_by_slug"], c3["cross_res"], split_third_parties_by_era=True)
        a3 = audit_chronology_and_topology(g3, docs, mentions, c3["intra_by_slug"], check_topology=True)
        save_pass_bundle(p3_dir, c3, g3, "Pass 3 (Travas Topológicas) — Árvore Genealógica")
        export_diff_report("Pass 2", "Pass 3", g2, g3, a2_topo, a3, c3.get("notes", []), c3.get("cost_usd", 0.0), p3_dir / "diff_pass2_vs_pass3.md", p3_dir / "diff_pass2_vs_pass3.json")
        graphs_by_pass[3], audits_by_pass[3] = g3, a3
        print(f"  [Pass 3 OK] {g3['stats']}")

    # ---------------- PASS 4 (Assinatura Familiar + Coerdeiros em Partilha, US$ 0 local) ----------------
    p4_dir = output_dir / "pass_4"
    if 4 in passes_to_run:
        c3 = json.loads((p3_dir / "resolution_cache.json").read_text(encoding="utf-8"))
        g3 = graphs_by_pass.get(3) or json.loads((p3_dir / "genealogia.json").read_text(encoding="utf-8"))
        a3 = audits_by_pass.get(3) or audit_chronology_and_topology(g3, docs, mentions, c3["intra_by_slug"], check_topology=True)
        intra4 = json.loads(json.dumps(c3["intra_by_slug"], ensure_ascii=False))
        cr4 = json.loads(json.dumps(c3["cross_res"], ensure_ascii=False))
        intra4, cr4, sig_notes = generic_family_signature_remerge(docs, intra4, cr4)
        g4, m_to_ind = build_final_graph(docs, mentions, intra4, cr4, split_third_parties_by_era=True)
        g4, coheir_notes = apply_generic_coheir_rule(docs, m_to_ind, g4)
        a4 = audit_chronology_and_topology(g4, docs, mentions, intra4, check_topology=True)
        c4 = {"generated_at": datetime.now().isoformat(timespec="seconds"), "cost_usd": 0.0, "intra_by_slug": intra4, "cross_res": cr4, "notes": sig_notes + coheir_notes}
        save_pass_bundle(p4_dir, c4, g4, "Pass 4 (Refinamento Final) — Árvore Genealógica")
        export_diff_report("Pass 3", "Pass 4", g3, g4, a3, a4, c4["notes"], 0.0, p4_dir / "diff_pass3_vs_pass4.md", p4_dir / "diff_pass3_vs_pass4.json")
        print(f"  [Pass 4 OK (US$ 0)] {g4['stats']}")
