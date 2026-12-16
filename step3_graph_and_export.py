import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from config import ASSETS_DIR, confidence_tier, extract_year, normalize_name_key


def compute_edge_confidence(evidences: list[dict], base_scores: list[int], has_ocr_unc: bool, is_cross_hypothesis: bool = False) -> tuple[int, str]:
    avg_base = sum(base_scores) / max(1, len(base_scores))
    score = avg_base
    distinct_pages = {(e["pdf"], e["page"]) for e in evidences}
    if len(distinct_pages) >= 2:
        score = min(100, score + 6)
    if len(distinct_pages) >= 3:
        score = min(100, score + 4)
    if has_ocr_unc:
        score = min(score, 68)
    if is_cross_hypothesis:
        score = min(score, 75)
    final_score = max(10, min(100, int(round(score))))
    return final_score, confidence_tier(final_score)


def extract_mentions_index(docs: list[dict]) -> tuple[dict, list[dict]]:
    mentions = {}
    doc_summaries = []

    for doc in docs:
        slug = doc["slug"]
        pdf_name = doc["source_pdf"]
        doc_fam = []
        for w in doc.get("windows", []):
            if w.get("error") or not w.get("data"):
                continue
            wid = w["window_id"]
            data = w["data"]
            local_to_global = {}

            for p in data.get("people", []):
                gid = f"{slug}__{wid}__{p['local_id']}"
                local_to_global[p["local_id"]] = gid
                mentions[gid] = {
                    "global_mention_id": gid,
                    "slug": slug,
                    "pdf": pdf_name,
                    "window_id": wid,
                    "page_start": w["page_start"],
                    "page_end": w["page_end"],
                    **p,
                    "norm_key": normalize_name_key(p.get("name_normalized") or p.get("name_literal") or ""),
                    "linked_relations": [],
                    "linked_events": [],
                    "linked_unions": [],
                }

            for u in data.get("unions", []):
                p1 = local_to_global.get(u.get("partner1_id", ""))
                p2 = local_to_global.get(u.get("partner2_id", ""))
                u_rec = {"slug": slug, "pdf": pdf_name, "window_id": wid, "p1_gid": p1, "p2_gid": p2, **u}
                if p1 in mentions:
                    mentions[p1]["linked_unions"].append(u_rec)
                if p2 in mentions:
                    mentions[p2]["linked_unions"].append(u_rec)

            for r in data.get("relations", []):
                sg = local_to_global.get(r.get("subject_id", ""))
                og = local_to_global.get(r.get("object_id", ""))
                r_rec = {"slug": slug, "pdf": pdf_name, "window_id": wid, "subj_gid": sg, "obj_gid": og, **r}
                if sg in mentions:
                    mentions[sg]["linked_relations"].append(r_rec)
                if og in mentions:
                    mentions[og]["linked_relations"].append(r_rec)

            for e in data.get("events", []):
                pgids = [local_to_global[pid] for pid in e.get("person_ids", []) if pid in local_to_global]
                e_rec = {"slug": slug, "pdf": pdf_name, "window_id": wid, "person_gids": pgids, **e}
                for pg in pgids:
                    if pg in mentions:
                        mentions[pg]["linked_events"].append(e_rec)

        for gid, m in mentions.items():
            if m["slug"] == slug and m.get("role_group") == "familia_herdeiros":
                rel_hints = [f"{r['relation_type']}({r.get('relation_detail','')})" for r in m["linked_relations"][:5]]
                evt_hints = [
                    f"{e['event_type']}:{e.get('date_iso_or_approx') or e.get('date_literal','')}:{(e.get('location') or {}).get('local_literal','')[:40]}"
                    for e in m["linked_events"][:3]
                ]
                doc_fam.append(
                    {
                        "id": gid,
                        "name_lit": m["name_literal"],
                        "name_norm": m["name_normalized"],
                        "aliases": m.get("aliases_in_window", []),
                        "roles": m.get("roles", []),
                        "sex": m.get("sex"),
                        "marital": m.get("marital_status"),
                        "age": m.get("age_text"),
                        "birth_status": m.get("birth_status"),
                        "deceased": m.get("is_deceased"),
                        "ocr_unc": m.get("has_ocr_uncertainty"),
                        "page": (m.get("evidence") or {}).get("page"),
                        "rel_hints": rel_hints,
                        "evt_hints": evt_hints,
                    }
                )
        doc_summaries.append({"slug": slug, "pdf": pdf_name, "mentions": doc_fam})

    return mentions, doc_summaries


def build_final_graph(
    docs: list[dict],
    mentions: dict,
    intra_clusters_by_slug: dict[str, list[dict]],
    cross_res: dict,
    split_third_parties_by_era: bool = False,
) -> tuple[dict, dict[str, str]]:
    mention_to_temp = {}
    temp_people = {}

    for slug, clusters in intra_clusters_by_slug.items():
        for cl in clusters:
            tid = f"{slug}__{cl['local_person_id']}"
            temp_people[tid] = {
                "temp_id": tid,
                "canonical_name": cl["canonical_name"],
                "aliases": set(cl.get("known_aliases", [])),
                "sex": cl.get("sex", "desconhecido"),
                "mention_ids": list(cl.get("member_mention_ids", [])),
                "needs_human_review": cl.get("needs_human_review", False),
                "review_notes": [cl["review_note"]] if cl.get("review_note") else [],
            }
            for mid in cl.get("member_mention_ids", []):
                mention_to_temp[mid] = tid

    parent = {tid: tid for tid in temp_people}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    cross_merge_meta = defaultdict(list)
    for mrg in cross_res.get("cross_inventory_merges", []):
        pids = [p for p in mrg.get("person_ids_to_merge", []) if p in temp_people]
        if len(pids) >= 2:
            for other in pids[1:]:
                union(pids[0], other)
            cross_merge_meta[find(pids[0])].append(mrg)

    groups = defaultdict(list)
    for tid in temp_people:
        groups[find(tid)].append(tid)

    temp_to_ind = {}
    mention_to_ind = {}
    people_out = []
    sorted_groups = sorted(
        groups.items(),
        key=lambda kv: (-sum(len(temp_people[t]["mention_ids"]) for t in kv[1]), temp_people[kv[0]]["canonical_name"]),
    )

    for idx, (root, tids) in enumerate(sorted_groups, start=1):
        ind_id = f"IND_{idx:03d}"
        for t in tids:
            temp_to_ind[t] = ind_id

        all_mids, all_aliases, all_roles, all_pdfs = [], set(), set(), set()
        marital_vals, birth_statuses, ages = set(), set(), set()
        deceased = absent = has_ocr_unc = needs_review = False
        evidences, review_notes, sexes = [], [], []

        cname = temp_people[root]["canonical_name"]
        if root in cross_merge_meta:
            cname = cross_merge_meta[root][0].get("canonical_name") or cname
            for cm in cross_merge_meta[root]:
                review_notes.append(f"[Cruzamento ({cm['confidence']}%)] {cm['rationale']}")
                if cm.get("needs_human_review"):
                    needs_review = True

        for t in tids:
            tp = temp_people[t]
            all_aliases.add(tp["canonical_name"])
            all_aliases.update(tp["aliases"])
            if tp["sex"] != "desconhecido":
                sexes.append(tp["sex"])
            if tp["needs_human_review"]:
                needs_review = True
            review_notes.extend(tp["review_notes"])
            for mid in tp["mention_ids"]:
                all_mids.append(mid)
                mention_to_ind[mid] = ind_id
                m = mentions.get(mid)
                if not m:
                    continue
                all_aliases.add(m["name_literal"])
                all_aliases.add(m["name_normalized"])
                all_aliases.update(m.get("aliases_in_window", []))
                all_roles.update(m.get("roles", []))
                all_pdfs.add(m["pdf"])
                if m.get("marital_status") and m["marital_status"] != "desconhecido":
                    marital_vals.add(m["marital_status"])
                if m.get("birth_status") and m["birth_status"] != "nao_informado":
                    birth_statuses.add(m["birth_status"])
                if m.get("age_text"):
                    ages.add(m["age_text"])
                if m.get("is_deceased"):
                    deceased = True
                if m.get("is_absent"):
                    absent = True
                if m.get("has_ocr_uncertainty"):
                    has_ocr_unc = True
                    needs_review = True
                ev = m.get("evidence") or {}
                if ev.get("quote"):
                    evidences.append({"pdf": m["pdf"], "page": ev.get("page"), "quote": ev["quote"]})

        seen_ev, uniq_ev = set(), []
        for e in evidences:
            k = (e["pdf"], e["page"], e["quote"])
            if k not in seen_ev:
                seen_ev.add(k)
                uniq_ev.append(e)

        all_aliases.discard(cname)
        all_aliases.discard("")
        people_out.append(
            {
                "id": ind_id,
                "canonical_name": cname,
                "aliases": sorted(all_aliases),
                "role_group": "familia_herdeiros",
                "roles": sorted(all_roles),
                "sex": sexes[0] if sexes else "desconhecido",
                "marital_statuses_observed": sorted(marital_vals),
                "birth_statuses_observed": sorted(birth_statuses),
                "ages_observed": sorted(ages),
                "is_deceased": deceased,
                "is_absent": absent,
                "has_ocr_uncertainty": has_ocr_unc,
                "needs_human_review": needs_review,
                "review_notes": list(dict.fromkeys(review_notes)),
                "inventories": sorted(all_pdfs),
                "mention_count": len(all_mids),
                "evidences": uniq_ev,
                "events": [],
            }
        )

    ind_by_id = {p["id"]: p for p in people_out}
    rel_buckets, union_buckets, event_buckets = defaultdict(list), defaultdict(list), defaultdict(list)

    for doc in docs:
        slug = doc["slug"]
        pdf_name = doc["source_pdf"]
        for w in doc.get("windows", []):
            if w.get("error") or not w.get("data"):
                continue
            wid = w["window_id"]
            data = w["data"]
            local_to_ind = {}
            for p in data.get("people", []):
                gid = f"{slug}__{wid}__{p['local_id']}"
                tid = mention_to_temp.get(gid)
                if tid in temp_to_ind:
                    local_to_ind[p["local_id"]] = temp_to_ind[tid]

            for u in data.get("unions", []):
                i1, i2 = local_to_ind.get(u.get("partner1_id", "")), local_to_ind.get(u.get("partner2_id", ""))
                if not i1 or not i2 or i1 == i2:
                    continue
                pair = tuple(sorted([i1, i2]))
                union_buckets[(pair[0], pair[1], u.get("union_type", "casamento_religioso_civil"))].append({"pdf": pdf_name, **u})

            for r in data.get("relations", []):
                s_ind, o_ind = local_to_ind.get(r.get("subject_id", "")), local_to_ind.get(r.get("object_id", ""))
                if not s_ind or not o_ind or s_ind == o_ind:
                    continue
                rel_buckets[(s_ind, r.get("relation_type", "outro"), o_ind)].append({"pdf": pdf_name, **r})

            for e in data.get("events", []):
                pids = sorted({local_to_ind[pid] for pid in e.get("person_ids", []) if pid in local_to_ind})
                if not pids:
                    continue
                loc = e.get("location") or {}
                ekey = (tuple(pids), e.get("event_type", "outro"), e.get("date_iso_or_approx") or e.get("date_literal") or "", loc.get("vila_cidade") or loc.get("local_literal") or "")
                event_buckets[ekey].append({"pdf": pdf_name, **e})

    unions_out = []
    for idx, ((i1, i2, utype), items) in enumerate(sorted(union_buckets.items()), start=1):
        evs, seen_ev, scores, notes, statuses = [], set(), [], [], set()
        for it in items:
            scores.append(it.get("confidence_local", 80))
            if it.get("marriage_order_note"):
                notes.append(it["marriage_order_note"])
            if it.get("status") and it["status"] != "desconhecido":
                statuses.add(it["status"])
            ev = it.get("evidence") or {}
            k = (it["pdf"], ev.get("page"), ev.get("quote", ""))
            if k not in seen_ev and ev.get("quote"):
                seen_ev.add(k)
                evs.append({"pdf": it["pdf"], "page": ev.get("page"), "quote": ev["quote"]})
        conf, tier = compute_edge_confidence(evs, scores, has_ocr_unc=False)
        unions_out.append(
            {
                "id": f"UNI_{idx:03d}",
                "partner1_id": i1,
                "partner2_id": i2,
                "partner1_name": ind_by_id[i1]["canonical_name"],
                "partner2_name": ind_by_id[i2]["canonical_name"],
                "union_type": utype,
                "marriage_order_notes": list(dict.fromkeys(notes)),
                "statuses": sorted(statuses),
                "confidence": conf,
                "confidence_tier": tier,
                "evidence_basis": "suspect" if conf < 70 else "explicit",
                "evidences": evs,
            }
        )

    relations_out = []
    for idx, ((s_ind, rtype, o_ind), items) in enumerate(sorted(rel_buckets.items()), start=1):
        evs, seen_ev, scores, details, reasons, ocr_unc = [], set(), [], [], [], False
        for it in items:
            scores.append(it.get("confidence_local", 80))
            if it.get("has_ocr_uncertainty"):
                ocr_unc = True
            if it.get("relation_detail"):
                details.append(it["relation_detail"])
            if it.get("confidence_reason"):
                reasons.append(it["confidence_reason"])
            ev = it.get("evidence") or {}
            k = (it["pdf"], ev.get("page"), ev.get("quote", ""))
            if k not in seen_ev and ev.get("quote"):
                seen_ev.add(k)
                evs.append({"pdf": it["pdf"], "page": ev.get("page"), "quote": ev["quote"]})
        conf, tier = compute_edge_confidence(evs, scores, has_ocr_unc=ocr_unc)
        relations_out.append(
            {
                "id": f"REL_{idx:03d}",
                "subject_id": s_ind,
                "subject_name": ind_by_id[s_ind]["canonical_name"],
                "relation_type": rtype,
                "relation_details": list(dict.fromkeys(details)),
                "object_id": o_ind,
                "object_name": ind_by_id[o_ind]["canonical_name"],
                "confidence": conf,
                "confidence_tier": tier,
                "evidence_basis": "suspect" if conf < 70 else "explicit",
                "has_ocr_uncertainty": ocr_unc,
                "rationale": reasons[0] if reasons else "",
                "is_hypothetical_cross_link": False,
                "evidences": evs,
            }
        )

    for hl in cross_res.get("hypothetical_links", []):
        s_ind = temp_to_ind.get(hl.get("subject_person_id", ""))
        o_ind = temp_to_ind.get(hl.get("object_person_id", ""))
        if not s_ind or not o_ind or s_ind == o_ind:
            continue
        conf = max(10, min(75, int(hl.get("confidence", 40))))
        relations_out.append(
            {
                "id": f"REL_{len(relations_out)+1:03d}",
                "subject_id": s_ind,
                "subject_name": ind_by_id[s_ind]["canonical_name"],
                "relation_type": hl.get("relation_type", "outro"),
                "relation_details": ["Ligação hipotética inferida entre documentos"],
                "object_id": o_ind,
                "object_name": ind_by_id[o_ind]["canonical_name"],
                "confidence": conf,
                "confidence_tier": confidence_tier(conf),
                "evidence_basis": "suspect",
                "has_ocr_uncertainty": False,
                "rationale": hl.get("rationale", ""),
                "is_hypothetical_cross_link": True,
                "evidences": [],
            }
        )

    events_out = []
    for idx, ((pids, etype, dt_key, loc_key), items) in enumerate(sorted(event_buckets.items()), start=1):
        it0 = items[0]
        evs, seen_ev, scores, notes = [], set(), [], []
        for it in items:
            scores.append(it.get("confidence_local", 85))
            if it.get("notes"):
                notes.append(it["notes"])
            ev = it.get("evidence") or {}
            k = (it["pdf"], ev.get("page"), ev.get("quote", ""))
            if k not in seen_ev and ev.get("quote"):
                seen_ev.add(k)
                evs.append({"pdf": it["pdf"], "page": ev.get("page"), "quote": ev["quote"]})
        conf, tier = compute_edge_confidence(evs, scores, has_ocr_unc=False)
        ev_obj = {
            "id": f"EVT_{idx:03d}",
            "person_ids": list(pids),
            "person_names": [ind_by_id[p]["canonical_name"] for p in pids],
            "event_type": etype,
            "event_type_other": it0.get("event_type_other", ""),
            "date_literal": it0.get("date_literal", ""),
            "date_iso_or_approx": it0.get("date_iso_or_approx", ""),
            "location": it0.get("location", {}),
            "notes": " | ".join(dict.fromkeys(notes)),
            "confidence": conf,
            "confidence_tier": tier,
            "evidences": evs,
        }
        events_out.append(ev_obj)
        for p in pids:
            ind_by_id[p]["events"].append(ev_obj)

    enslaved_map = {}
    for m in mentions.values():
        if m.get("role_group") == "escravizados":
            k = (m["slug"], m["norm_key"] or m["name_literal"])
            rec = enslaved_map.setdefault(k, {"name_canonical": m["name_normalized"] or m["name_literal"], "aliases": set(), "pdf": m["pdf"], "sex": m.get("sex"), "ages": set(), "notes": set(), "evidences": []})
            rec["aliases"].add(m["name_literal"])
            if m.get("age_text"):
                rec["ages"].add(m["age_text"])
            rec["notes"].update(m.get("roles", []))
            ev = m.get("evidence") or {}
            if ev.get("quote"):
                rec["evidences"].append({"pdf": m["pdf"], "page": ev.get("page"), "quote": ev["quote"]})

    enslaved_out = [
        {"id": f"ESC_{i:03d}", "name": v["name_canonical"], "aliases": sorted(v["aliases"]), "pdf": v["pdf"], "sex": v["sex"], "ages": sorted(v["ages"]), "notes": sorted(v["notes"]), "evidences": v["evidences"][:5]}
        for i, v in enumerate(sorted(enslaved_map.values(), key=lambda x: (x["pdf"], x["name_canonical"])), start=1)
    ]

    if split_third_parties_by_era:
        third_out = _build_third_parties_by_era(docs, mentions)
    else:
        third_out = _build_third_parties_simple(mentions)

    graph = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "stats": {
            "inventories_count": len(docs),
            "family_people_count": len(people_out),
            "unions_count": len(unions_out),
            "relations_count": len(relations_out),
            "events_count": len(events_out),
            "enslaved_count": len(enslaved_out),
            "third_parties_count": len(third_out),
        },
        "general_genealogy_notes": cross_res.get("general_genealogy_notes", []),
        "people": people_out,
        "unions": unions_out,
        "relations": relations_out,
        "events": events_out,
        "enslaved": enslaved_out,
        "third_parties": third_out,
    }
    return graph, mention_to_ind


def _build_third_parties_simple(mentions: dict) -> list[dict]:
    tp_map = {}
    for m in mentions.values():
        if m.get("role_group") != "juizo_terceiros":
            continue
        k = m["norm_key"] or m["name_literal"]
        rec = tp_map.setdefault(k, {"name_canonical": m["name_normalized"] or m["name_literal"], "aliases": set(), "inventories": set(), "roles": set(), "evidences": []})
        rec["aliases"].add(m["name_literal"])
        rec["inventories"].add(m["pdf"])
        rec["roles"].update(m.get("roles", []))
        ev = m.get("evidence") or {}
        if ev.get("quote") and len(rec["evidences"]) < 5:
            rec["evidences"].append({"pdf": m["pdf"], "page": ev.get("page"), "quote": ev["quote"]})
    return [
        {"id": f"TER_{i:03d}", "name": v["name_canonical"], "aliases": sorted(v["aliases"]), "inventories": sorted(v["inventories"]), "roles": sorted(v["roles"]), "evidences": v["evidences"]}
        for i, v in enumerate(sorted(tp_map.values(), key=lambda x: (-len(x["inventories"]), x["name_canonical"])), start=1)
    ]


def _build_third_parties_by_era(docs: list[dict], mentions: dict) -> list[dict]:
    pdf_years = {}
    for d in docs:
        ys = [extract_year(e.get("date_iso_or_approx") or e.get("date_literal")) for w in d.get("windows", []) for e in (w.get("data") or {}).get("events", [])]
        ys = sorted(y for y in ys if y)
        if ys:
            pdf_years[d["source_pdf"]] = ys[len(ys) // 2]

    buckets = defaultdict(list)
    for m in mentions.values():
        if m.get("role_group") != "juizo_terceiros":
            continue
        nk = m["norm_key"] or m["name_literal"]
        myears = [extract_year(e.get("date_iso_or_approx") or e.get("date_literal")) for e in m.get("linked_events", [])]
        myears = [y for y in myears if y]
        ref_y = min(myears) if myears else pdf_years.get(m["pdf"], 1800)
        buckets[nk].append((ref_y, m))

    new_thirds = []
    for nk, items in sorted(buckets.items()):
        items.sort(key=lambda x: x[0])
        era_groups = []
        for ry, m in items:
            if not era_groups or (ry - era_groups[-1]["min_y"] > 45):
                era_groups.append({"min_y": ry, "max_y": ry, "members": [m]})
            else:
                era_groups[-1]["max_y"] = max(era_groups[-1]["max_y"], ry)
                era_groups[-1]["members"].append(m)
        for eg in era_groups:
            mems = eg["members"]
            evs, seen_e = [], set()
            for m in mems:
                ev = m.get("evidence") or {}
                k = (m["pdf"], ev.get("page"), ev.get("quote", ""))
                if ev.get("quote") and k not in seen_e and len(evs) < 5:
                    seen_e.add(k)
                    evs.append({"pdf": m["pdf"], "page": ev.get("page"), "quote": ev["quote"]})
            era_lbl = f"{eg['min_y']}" if eg["min_y"] == eg["max_y"] else f"{eg['min_y']}–{eg['max_y']}"
            new_thirds.append(
                {
                    "id": "",
                    "name": mems[0].get("name_normalized") or mems[0]["name_literal"],
                    "era_approx": era_lbl,
                    "aliases": sorted({m["name_literal"] for m in mems}),
                    "inventories": sorted({m["pdf"] for m in mems}),
                    "roles": sorted({r for m in mems for r in m.get("roles", [])}),
                    "evidences": evs,
                }
            )
    new_thirds.sort(key=lambda x: (-len(x["inventories"]), x["name"]))
    for i, t in enumerate(new_thirds, start=1):
        t["id"] = f"TER_{i:03d}"
    return new_thirds


def export_revisao_humana(graph: dict, out_path: Path) -> None:
    lines = [
        "# Relatório de Revisão Humana e Confiabilidade Genealógica",
        f"- **Gerado em:** {graph['generated_at']}",
        f"- **Pessoas da família consolidadas:** {graph['stats']['family_people_count']}",
        f"- **Uniões:** {graph['stats']['unions_count']} | **Relações:** {graph['stats']['relations_count']} | **Eventos:** {graph['stats']['events_count']}",
        "",
        "## 1. Notas Gerais sobre Elos e Lacunas entre os Documentos",
    ]
    for note in graph.get("general_genealogy_notes", []):
        lines.append(f"- {note}")

    lines.extend(["", "## 2. Relações Hipotéticas / Baixa Confiabilidade (< 75%)"])
    low_rels = sorted([r for r in graph["relations"] if r["confidence"] < 75], key=lambda x: x["confidence"])
    if not low_rels:
        lines.append("- Nenhuma relação abaixo de 75%.")
    for r in low_rels:
        tag = "CRUZAMENTO HIPOTÉTICO" if r.get("is_hypothetical_cross_link") else ("INCERTEZA OCR/RASGO" if r.get("has_ocr_uncertainty") else "INDÍCIO")
        lines.append(f"- **[{r['confidence']}% — {r['confidence_tier'].upper()} | {tag}]** `{r['subject_name']}` — *{r['relation_type']}* → `{r['object_name']}`")
        if r.get("rationale"):
            lines.append(f"  - *Justificativa:* {r['rationale']}")
        for ev in r.get("evidences", [])[:3]:
            lines.append(f"  - *Evidência:* `{ev['pdf']}` pág. {ev['page']}: \"{ev['quote']}\"")

    lines.extend(["", "## 3. Pessoas com Incerteza ou Marcadas para Revisão"])
    for p in graph["people"]:
        if p["needs_human_review"] or p["has_ocr_uncertainty"]:
            lines.append(f"- **{p['id']} — {p['canonical_name']}** ({', '.join(p['inventories'])})")
            for rn in p.get("review_notes", []):
                lines.append(f"  - {rn}")
            for ev in p.get("evidences", [])[:2]:
                lines.append(f"  - *Trecho:* `{ev['pdf']}` pág. {ev['page']}: \"{ev['quote']}\"")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def export_gedcom(graph: dict, out_path: Path) -> None:
    lines = ["0 HEAD", "1 SOUR PIPELINE_GENERICO_GENEALOGIA", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8"]
    ged_id_map = {p["id"]: f"@I{i}@" for i, p in enumerate(graph["people"], start=1)}
    event_tag_map = {
        "nascimento": "BIRT", "batismo": "CHR", "crisma": "CONF", "casamento": "MARR",
        "separacao_divorcio": "DIV", "obito": "DEAT", "sepultamento": "BURI",
        "testamento": "WILL", "moradia_residencia": "RESI",
    }

    fams, union_by_pair = [], {}
    p_by_id = {p["id"]: p for p in graph["people"]}
    for idx, u in enumerate(graph["unions"], start=1):
        fid = f"@F{idx}@"
        pair = tuple(sorted([u["partner1_id"], u["partner2_id"]]))
        p1, p2 = p_by_id.get(u["partner1_id"]), p_by_id.get(u["partner2_id"])
        husb, wife = u["partner1_id"], u["partner2_id"]
        if p1 and p2 and p1["sex"] == "F" and p2["sex"] == "M":
            husb, wife = u["partner2_id"], u["partner1_id"]
        fobj = {"fid": fid, "husb": husb, "wife": wife, "children": set(), "union": u}
        fams.append(fobj)
        union_by_pair[pair] = fobj

    parent_map = defaultdict(set)
    for r in graph["relations"]:
        if r["confidence"] < 40:
            continue
        if r["relation_type"] == "filho_de":
            parent_map[r["subject_id"]].add(r["object_id"])
        elif r["relation_type"] == "pai_mae_de":
            parent_map[r["object_id"]].add(r["subject_id"])

    single_parent_fams, ind_fams_spouse, ind_fam_child = {}, defaultdict(list), {}
    for child_id, parents in parent_map.items():
        plist = sorted(parents)
        matched = None
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                if (plist[i], plist[j]) in union_by_pair:
                    matched = union_by_pair[(plist[i], plist[j])]
                    break
            if matched:
                break
        if not matched and plist:
            for fobj in fams:
                if plist[0] in (fobj["husb"], fobj["wife"]) and len(plist) == 1:
                    matched = fobj
                    break
            if not matched:
                key = tuple(plist[:2])
                if key not in single_parent_fams:
                    single_parent_fams[key] = {"fid": f"@F{len(fams)+len(single_parent_fams)+1}@", "husb": key[0], "wife": key[1] if len(key) > 1 else None, "children": set(), "union": None}
                matched = single_parent_fams[key]
        if matched:
            matched["children"].add(child_id)
            ind_fam_child[child_id] = matched["fid"]

    all_fams = fams + list(single_parent_fams.values())
    for fobj in all_fams:
        if fobj["husb"]:
            ind_fams_spouse[fobj["husb"]].append(fobj["fid"])
        if fobj["wife"]:
            ind_fams_spouse[fobj["wife"]].append(fobj["fid"])

    for p in graph["people"]:
        lines.append(f"0 {ged_id_map[p['id']]} INDI")
        lines.append(f"1 NAME {p['canonical_name']}")
        if p["sex"] in ("M", "F"):
            lines.append(f"1 SEX {p['sex']}")
        for ev in p.get("events", []):
            tag = event_tag_map.get(ev["event_type"], "EVEN")
            lines.append(f"1 {tag}")
            if tag == "EVEN":
                lines.append(f"2 TYPE {ev.get('event_type_other') or ev['event_type']}")
            if ev.get("date_iso_or_approx") or ev.get("date_literal"):
                lines.append(f"2 DATE {ev.get('date_iso_or_approx') or ev.get('date_literal')}")
            loc = (ev.get("location") or {}).get("local_literal")
            if loc:
                lines.append(f"2 PLAC {loc}")
        for fid in ind_fams_spouse.get(p["id"], []):
            lines.append(f"1 FAMS {fid}")
        if p["id"] in ind_fam_child:
            lines.append(f"1 FAMC {ind_fam_child[p['id']]}")

    for fobj in all_fams:
        lines.append(f"0 {fobj['fid']} FAM")
        if fobj["husb"] in ged_id_map:
            lines.append(f"1 HUSB {ged_id_map[fobj['husb']]}")
        if fobj["wife"] in ged_id_map:
            lines.append(f"1 WIFE {ged_id_map[fobj['wife']]}")
        for ch in sorted(fobj["children"]):
            if ch in ged_id_map:
                lines.append(f"1 CHIL {ged_id_map[ch]}")
    lines.append("0 TRLR")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def export_diff_report(
    label_a: str,
    label_b: str,
    g_a: dict,
    g_b: dict,
    audit_a: list[dict],
    audit_b: list[dict],
    extra_notes: list[str],
    cost_usd: float,
    out_md: Path,
    out_json: Path,
) -> None:
    sa, sb = g_a["stats"], g_b["stats"]
    na = {p["canonical_name"] for p in g_a["people"]}
    nb = {p["canonical_name"] for p in g_b["people"]}

    diff_data = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "cost_usd": round(cost_usd, 6),
        "stats_before": sa,
        "stats_after": sb,
        "audit_before_count": len(audit_a),
        "audit_after_count": len(audit_b),
        "only_in_before": sorted(na - nb),
        "only_in_after": sorted(nb - na),
        "notes": extra_notes,
    }
    out_json.write_text(json.dumps(diff_data, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# Diff: {label_a} vs {label_b}",
        f"- **Gerado em:** {diff_data['generated_at']}",
        f"- **Custo desta etapa:** **${cost_usd:.4f} USD**",
        "",
        "## 1. Métricas Gerais",
        f"| Métrica | {label_a} | {label_b} | Diferença |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for k, lbl in [
        ("family_people_count", "Pessoas (família)"),
        ("unions_count", "Uniões"),
        ("relations_count", "Relações"),
        ("events_count", "Eventos"),
        ("enslaved_count", "Escravizados"),
        ("third_parties_count", "Juízo / Terceiros"),
    ]:
        va, vb = sa[k], sb[k]
        d = vb - va
        lines.append(f"| {lbl} | {va} | {vb} | {'+' if d > 0 else ''}{d} |")

    lines.extend(["", f"## 2. Alterações Registradas ({label_b})"])
    for n in extra_notes:
        lines.append(f"- {n}")

    lines.extend(["", f"## 3. Alertas do Auditor ({label_a}: {len(audit_a)} → {label_b}: {len(audit_b)})"])
    for f in audit_b:
        lines.append(f"- **[{f['severity']}] {f['type']}** — `{f['person_id']} {f['person_name']}`: {f['detail']}")

    out_md.write_text("\n".join(lines), encoding="utf-8")


def export_interactive_html(graph: dict, out_path: Path, title: str = "Árvore Genealógica & Evidências") -> None:
    data_json = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    local_vis = ASSETS_DIR / "vis-network.min.js"
    if local_vis.exists():
        vis_script_tag = f"<script>\n{local_vis.read_text(encoding='utf-8')}\n</script>"
    else:
        vis_script_tag = '<script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>'

    html_doc = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  {vis_script_tag}
  <style>
    :root {{ --bg:#0f172a; --panel:#1e293b; --border:#334155; --text:#f1f5f9; --muted:#94a3b8; --accent:#38bdf8; }}
    * {{ box-sizing: border-box; }}
    html, body {{ height: 100%; overflow: hidden; margin: 0; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); display: flex; flex-direction: column; }}
    header {{ flex: 0 0 auto; padding: 10px 16px; background: var(--panel); border-bottom: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; }}
    header h1 {{ margin: 0; font-size: 15px; font-weight: 600; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12.5px; }}
    input[type="text"], select {{ background: #0f172a; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 5px 9px; font-size: 12.5px; max-width: 230px; }}
    .main {{ flex: 1 1 auto; display: grid; grid-template-columns: 1fr 440px; grid-template-rows: minmax(0, 1fr); min-height: 0; overflow: hidden; }}
    .stage-wrap {{ position: relative; width: 100%; height: 100%; min-height: 0; overflow: hidden; background: #0b1120; display: flex; flex-direction: column; }}
    .subbar {{ flex: 0 0 auto; padding: 8px 14px; background: #131c2e; border-bottom: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; font-size: 12px; }}
    .canvas-area {{ position: relative; flex: 1 1 auto; min-height: 0; overflow: hidden; }}
    #network {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
    #treeView {{ position: absolute; inset: 0; overflow: auto; padding: 22px; background: radial-gradient(circle at top, #131f38 0%, #0b1120 75%); }}
    .hidden {{ display: none !important; }}
    aside {{ background: var(--panel); border-left: 1px solid var(--border); overflow-y: auto; overflow-x: hidden; min-height: 0; padding: 14px; display: flex; flex-direction: column; gap: 10px; word-break: break-word; }}
    .card {{ background: #0f172a; border: 1px solid var(--border); border-radius: 8px; padding: 11px; }}
    .badge {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
    .b-doc {{ background: rgba(34,197,94,0.2); color: #86efac; }}
    .b-prov {{ background: rgba(56,189,248,0.2); color: #7dd3fc; }}
    .b-hip {{ background: rgba(245,158,11,0.2); color: #fcd34d; }}
    .b-esp {{ background: rgba(239,68,68,0.2); color: #fca5a5; }}
    .quote {{ font-family: Georgia, serif; font-size: 12px; color: #cbd5e1; border-left: 3px solid var(--accent); padding-left: 8px; margin: 6px 0; }}
    .small {{ font-size: 12px; color: var(--muted); }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .btn, .tab-btn {{ background: #0f172a; color: var(--muted); border: 1px solid var(--border); border-radius: 6px; padding: 5px 10px; cursor: pointer; font-size: 12px; }}
    .btn:hover, .tab-btn:hover {{ color: var(--text); border-color: #64748b; }}
    .tab-btn.active {{ color: var(--text); border-color: var(--accent); background: rgba(56,189,248,0.12); }}
    .rel-chip {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; text-align: left; background: #162033; border: 1px solid #2a3954; border-radius: 6px; padding: 6px 9px; margin-top: 5px; cursor: pointer; color: var(--text); font-size: 12.5px; }}
    .rel-chip:hover {{ border-color: var(--accent); background: #1b2a44; }}
    .rel-group-title {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-top: 10px; font-weight: 700; }}
    .tree-canvas {{ transform-origin: top center; display: flex; flex-direction: column; align-items: center; gap: 18px; min-width: max-content; margin: 0 auto; }}
    .gen-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: #64748b; margin-bottom: 6px; text-align: center; font-weight: 700; }}
    .gen-row {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 14px; align-items: flex-start; }}
    .pnode {{ position: relative; min-width: 175px; max-width: 225px; background: #162238; border: 1.5px solid #475569; border-radius: 9px; padding: 8px 10px; cursor: pointer; transition: transform 0.12s, border-color 0.12s; }}
    .pnode:hover {{ transform: translateY(-2px); border-color: var(--accent); }}
    .pnode.sex-M {{ border-left: 4px solid #3b82f6; }}
    .pnode.sex-F {{ border-left: 4px solid #ec4899; }}
    .pnode.multi-inv {{ box-shadow: 0 0 0 1px rgba(250,204,21,0.55); }}
    .pnode.is-focus {{ background: linear-gradient(135deg, #075985 0%, #0c4a6e 100%); border: 2.5px solid #fbbf24; box-shadow: 0 0 22px rgba(251,191,36,0.32), 0 0 12px rgba(56,189,248,0.28); min-width: 205px; padding: 11px 13px; }}
    .pnode.is-focus .pnode-name {{ font-size: 13.5px; color: #ffffff; }}
    .focus-pill {{ display: inline-block; background: #fbbf24; color: #0f172a; font-size: 10px; font-weight: 800; letter-spacing: 0.05em; padding: 2px 7px; border-radius: 999px; margin-bottom: 5px; }}
    .pnode.is-selected {{ outline: 2px solid #38bdf8; }}
    .pnode-name {{ font-size: 12.5px; font-weight: 700; color: #f8fafc; line-height: 1.25; }}
    .pnode-meta {{ font-size: 11px; color: #94a3b8; margin-top: 3px; line-height: 1.3; }}
    .pnode-actions {{ display: flex; justify-content: space-between; align-items: center; margin-top: 6px; gap: 6px; }}
    .mini-link {{ font-size: 10.5px; color: var(--accent); background: rgba(56,189,248,0.12); border: 1px solid rgba(56,189,248,0.3); border-radius: 4px; padding: 1px 6px; cursor: pointer; }}
    .focal-gen-row {{ display: flex; flex-direction: row; align-items: center; justify-content: center; gap: 0; }}
    .siblings-side {{ display: flex; flex-direction: column; gap: 8px; padding: 10px; border: 1px dashed #334155; border-radius: 10px; background: rgba(15,23,42,0.42); max-height: 430px; overflow-y: auto; }}
    .siblings-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 8px; max-width: 400px; }}
    .h-connector {{ width: 24px; height: 2px; background: #475569; flex: 0 0 auto; }}
    .couple-box {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 10px; padding: 14px; border: 1.5px solid #334155; border-radius: 12px; background: rgba(15,23,42,0.72); }}
    .spouse-link {{ display: flex; flex-direction: column; align-items: center; font-size: 11px; color: #94a3b8; }}
    .children-branch {{ display: flex; flex-direction: column; align-items: center; border-top: 2px solid #475569; padding-top: 14px; width: 100%; }}
    .union-group {{ display: flex; flex-direction: column; align-items: center; background: rgba(30,41,59,0.45); border: 1px solid #283548; border-radius: 10px; padding: 10px 12px; gap: 10px; }}
    .child-col {{ display: flex; flex-direction: column; align-items: center; gap: 8px; }}
    .grandchild-list {{ display: flex; flex-direction: column; gap: 6px; padding-left: 12px; border-left: 2px solid #334155; margin-top: 2px; }}
    .v-connector {{ width: 2px; height: 16px; background: #475569; margin: 0 auto; }}
    @media (max-width: 960px) {{ .main {{ grid-template-columns: 1fr; grid-template-rows: minmax(0, 55vh) minmax(0, 1fr); }} }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>{title}</h1>
      <div class="small" id="stats-bar"></div>
    </div>
    <div class="controls">
      <button class="tab-btn active" id="modeTreeBtn" onclick="setViewMode('tree')">Árvore (FamilySearch)</button>
      <button class="tab-btn" id="modeGraphBtn" onclick="setViewMode('graph')">Grafo Completo (Rede)</button>
      <select id="pdfFilter"><option value="">Todos os documentos</option></select>
      <label style="display:flex;align-items:center;gap:4px;cursor:pointer;" title="Ocultar vínculos abaixo de 70%">
        <input type="checkbox" id="hideSuspectsChk" /> Ocultar suspeitos (&lt;70%)
      </label>
      <label>Conf. mín.: <strong id="confVal">0%</strong>
        <input type="range" id="confSlider" min="0" max="95" step="5" value="0" />
      </label>
    </div>
  </header>
  <div class="main">
    <div class="stage-wrap">
      <div class="subbar">
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
          <input type="text" id="searchBox" placeholder="Filtrar / buscar pessoa..." />
          <span id="treeFocusControls" style="display:flex;gap:6px;align-items:center;">
            <span>Pessoa focal:</span>
            <select id="focusSelect"></select>
          </span>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <span class="small" style="display:flex;gap:6px;align-items:center;">
            <span class="badge b-doc">≥95% Literal</span>
            <span class="badge b-prov">70–94% Provável/Coerdeiro</span>
            <span class="badge b-hip">&lt;70% Suspeito</span>
          </span>
          <span id="treeZoomControls" style="display:flex;gap:4px;align-items:center;">
            <button class="btn" onclick="changeTreeZoom(-0.12)">−</button>
            <span id="zoomPct">100%</span>
            <button class="btn" onclick="changeTreeZoom(0.12)">+</button>
            <button class="btn" onclick="resetTreeZoom()">100%</button>
          </span>
          <button class="btn hidden" id="graphCenterBtn" onclick="resetView()">Centralizar Grafo</button>
        </div>
      </div>
      <div class="canvas-area" id="canvasWrap">
        <div id="treeView"></div>
        <div id="network" class="hidden"></div>
      </div>
    </div>
    <aside>
      <div class="tabs">
        <button class="tab-btn active" id="tabDetailsBtn" onclick="showTab('details')">Detalhes</button>
        <button class="tab-btn" id="tabPeopleBtn" onclick="showTab('people')">Pessoas</button>
        <button class="tab-btn" id="tabExtraBtn" onclick="showTab('extra')">Escrav./Terceiros</button>
        <button class="tab-btn" id="tabNotesBtn" onclick="showTab('notes')">Notas</button>
      </div>
      <div id="panelContent"></div>
    </aside>
  </div>

  <script>
    const GRAPH = {data_json};
    const peopleById = Object.fromEntries(GRAPH.people.map(p => [p.id, p]));
    let network = null, nodesDS = null, edgesDS = null, currentTab = 'details', viewMode = 'tree';
    let focusPersonId = (GRAPH.people[0] || {{}}).id || '';
    let selectedPersonId = focusPersonId, navHistory = [], treeZoom = 1.0, lastSelectedHtml = '';

    document.getElementById('stats-bar').textContent =
      `${{GRAPH.stats.family_people_count}} pessoas • ${{GRAPH.stats.unions_count}} uniões • ${{GRAPH.stats.relations_count}} relações • ${{GRAPH.stats.events_count}} eventos • ${{GRAPH.stats.enslaved_count}} escravizados • ${{GRAPH.stats.third_parties_count}} terceiros`;

    const pdfSet = new Set();
    GRAPH.people.forEach(p => p.inventories.forEach(i => pdfSet.add(i)));
    const pdfSelect = document.getElementById('pdfFilter');
    [...pdfSet].sort().forEach(pdf => {{
      const opt = document.createElement('option'); opt.value = pdf; opt.textContent = pdf; pdfSelect.appendChild(opt);
    }});

    const badgeClass = t => t === 'documentado' ? 'b-doc' : (t === 'provavel' ? 'b-prov' : (t === 'hipotetico' ? 'b-hip' : 'b-esp'));
    const edgeColor = c => c >= 95 ? '#22c55e' : (c >= 70 ? '#38bdf8' : (c >= 40 ? '#f59e0b' : '#ef4444'));
    const tierOf = c => c >= 95 ? 'documentado' : (c >= 70 ? 'provavel' : (c >= 40 ? 'hipotetico' : 'especulativo'));
    const esc = s => String(s || '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));

    function getMinConf() {{
      const sv = parseInt(document.getElementById('confSlider').value, 10) || 0;
      return document.getElementById('hideSuspectsChk').checked ? Math.max(sv, 70) : sv;
    }}
    function getFilteredPeople() {{
      const q = document.getElementById('searchBox').value.trim().toLowerCase(), pdfF = pdfSelect.value;
      return GRAPH.people.filter(p => {{
        if (pdfF && !p.inventories.includes(pdfF)) return false;
        if (!q) return true;
        return [p.canonical_name, ...p.aliases, ...p.events.map(e => (e.location||{{}}).local_literal || '')].join(' ').toLowerCase().includes(q);
      }});
    }}
    function shortLifespan(p) {{
      if (!p) return '';
      const births = [], deaths = [], invs = [];
      (p.events || []).forEach(e => {{
        const y = ((e.date_iso_or_approx || e.date_literal || '').match(/\\b(1[5-9]\\d{{2}}|20\\d{{2}})\\b/) || [])[1];
        if (!y) return;
        if (e.event_type === 'nascimento' || e.event_type === 'batismo') births.push(y);
        else if (e.event_type === 'obito') deaths.push(y);
        else invs.push(y);
      }});
      const parts = [];
      if (births.length) parts.push('*' + births[0]);
      if (deaths.length) parts.push('†' + deaths[0]);
      if (!parts.length && invs.length) {{ const s = [...new Set(invs)].sort(); parts.push(s.length > 1 ? `${{s[0]}}–${{s[s.length-1]}}` : s[0]); }}
      if ((p.ages_observed || []).length) parts.push(p.ages_observed[0]);
      return parts.join(' • ');
    }}

    function getKinship(pid) {{
      const minConf = getMinConf();
      const parents = new Map(), children = new Map(), spouses = new Map(), explicitSibs = new Map(), explicitGrands = new Map(), explicitGrandkids = new Map(), others = [];
      const addMap = (m, id, label, conf, meta) => {{ if (id && id !== pid && peopleById[id]) {{ const cur = m.get(id); if (!cur || conf > cur.conf) m.set(id, {{ id, person: peopleById[id], label, conf, meta }}); }} }};

      GRAPH.unions.forEach(u => {{
        if (u.confidence < minConf) return;
        const note = (u.marriage_order_notes || []).join('; ');
        const lbl = (u.union_type === 'uniao_extraconjugal' ? 'União extraconjugal' : 'Cônjuge') + (note ? ` (${{note}})` : '');
        if (u.partner1_id === pid) addMap(spouses, u.partner2_id, lbl, u.confidence, u);
        if (u.partner2_id === pid) addMap(spouses, u.partner1_id, lbl, u.confidence, u);
      }});

      GRAPH.relations.forEach(r => {{
        if (r.confidence < minConf) return;
        const t = r.relation_type;
        if (r.subject_id === pid) {{
          if (t === 'filho_de') addMap(parents, r.object_id, 'Pai / Mãe', r.confidence, r);
          else if (t === 'pai_mae_de') addMap(children, r.object_id, 'Filho(a)', r.confidence, r);
          else if (['conjuge_de', 'ex_conjuge_de', 'amante_parceiro_extraconjugal'].includes(t)) addMap(spouses, r.object_id, t.replace(/_/g, ' '), r.confidence, r);
          else if (t === 'irmao_de' || t === 'meio_irmao_de') addMap(explicitSibs, r.object_id, t === 'meio_irmao_de' ? 'Meio-irmão(ã)' : 'Irmão(ã)', r.confidence, r);
          else if (t === 'neto_de') addMap(explicitGrands, r.object_id, 'Avô / Avó', r.confidence, r);
          else if (t === 'avo_de') addMap(explicitGrandkids, r.object_id, 'Neto(a)', r.confidence, r);
          else others.push({{ id: r.object_id, person: peopleById[r.object_id], label: t.replace(/_/g,' ') + (r.relation_details.length ? ` (${{r.relation_details[0]}})` : ''), conf: r.confidence, meta: r }});
        }} else if (r.object_id === pid) {{
          if (t === 'filho_de') addMap(children, r.subject_id, 'Filho(a)', r.confidence, r);
          else if (t === 'pai_mae_de') addMap(parents, r.subject_id, 'Pai / Mãe', r.confidence, r);
          else if (['conjuge_de', 'ex_conjuge_de', 'amante_parceiro_extraconjugal'].includes(t)) addMap(spouses, r.subject_id, t.replace(/_/g, ' '), r.confidence, r);
          else if (t === 'irmao_de' || t === 'meio_irmao_de') addMap(explicitSibs, r.subject_id, t === 'meio_irmao_de' ? 'Meio-irmão(ã)' : 'Irmão(ã)', r.confidence, r);
          else if (t === 'neto_de') addMap(explicitGrandkids, r.subject_id, 'Neto(a)', r.confidence, r);
          else if (t === 'avo_de') addMap(explicitGrands, r.subject_id, 'Avô / Avó', r.confidence, r);
          else {{
            const invMap = {{ sogro_de:'Genro / Nora', genro_nora_de:'Sogro(a)', tio_sobrinho_de:'Sobrinho(a) / Tio(a)', primo_de:'Primo(a)', padrinho_madrinha_de:'Afilhado(a)', tutor_curador_de:'Tutelado(a)', senhor_de_escravizado:'Senhor(a)' }};
            others.push({{ id: r.subject_id, person: peopleById[r.subject_id], label: invMap[t] || `inverso(${{t.replace(/_/g,' ')}})`, conf: r.confidence, meta: r }});
          }}
        }}
      }});

      const myParents = new Set(parents.keys()), sibs = new Map(explicitSibs);
      if (myParents.size > 0) {{
        GRAPH.relations.forEach(r => {{
          if (r.confidence < minConf) return;
          let sibId = null, parId = null;
          if (r.relation_type === 'filho_de' && myParents.has(r.object_id)) {{ sibId = r.subject_id; parId = r.object_id; }}
          if (r.relation_type === 'pai_mae_de' && myParents.has(r.subject_id)) {{ sibId = r.object_id; parId = r.subject_id; }}
          if (sibId && sibId !== pid && peopleById[sibId] && !sibs.has(sibId)) {{
            const pConf = Math.min(parents.get(parId).conf, r.confidence);
            const isCoheir = (r.relation_details || []).some(d => d.toLowerCase().includes('coerdeiro')) || (parents.get(parId).meta && (parents.get(parId).meta.relation_details || []).some(d => d.toLowerCase().includes('coerdeiro')));
            sibs.set(sibId, {{ id: sibId, person: peopleById[sibId], label: isCoheir ? 'Coerdeiro provável / Irmão(ã)' : 'Irmão(ã) / Meio-irmão(ã)', conf: pConf, meta: r }});
          }}
        }});
      }}

      function directRelIds(targetId, wantParents) {{
        const res = [];
        GRAPH.relations.forEach(r => {{
          if (r.confidence < minConf) return;
          if (wantParents) {{
            if (r.subject_id === targetId && r.relation_type === 'filho_de') res.push({{ id: r.object_id, conf: r.confidence }});
            if (r.object_id === targetId && r.relation_type === 'pai_mae_de') res.push({{ id: r.subject_id, conf: r.confidence }});
          }} else {{
            if (r.object_id === targetId && r.relation_type === 'filho_de') res.push({{ id: r.subject_id, conf: r.confidence }});
            if (r.subject_id === targetId && r.relation_type === 'pai_mae_de') res.push({{ id: r.object_id, conf: r.confidence }});
          }}
        }});
        return res;
      }}

      const grands = new Map(explicitGrands), grandkids = new Map(explicitGrandkids);
      parents.forEach(par => directRelIds(par.id, true).forEach(gp => {{ if (gp.id !== pid && peopleById[gp.id] && !grands.has(gp.id)) grands.set(gp.id, {{ id: gp.id, person: peopleById[gp.id], label: 'Avô / Avó', conf: Math.min(par.conf, gp.conf), meta: null }}); }}));
      children.forEach(ch => directRelIds(ch.id, false).forEach(gk => {{ if (gk.id !== pid && peopleById[gk.id] && !grandkids.has(gk.id)) grandkids.set(gk.id, {{ id: gk.id, person: peopleById[gk.id], label: 'Neto(a)', conf: Math.min(ch.conf, gk.conf), meta: null }}); }}));

      return {{ parents: [...parents.values()], spouses: [...spouses.values()], children: [...children.values()], siblings: [...sibs.values()], grandparents: [...grands.values()], grandchildren: [...grandkids.values()], others: others.filter(o => o.person) }};
    }}

    function populateFocusSelect() {{
      const sel = document.getElementById('focusSelect'), sorted = [...getFilteredPeople()].sort((a,b) => a.canonical_name.localeCompare(b.canonical_name, 'pt'));
      sel.innerHTML = '';
      sorted.forEach(p => {{ const opt = document.createElement('option'); opt.value = p.id; opt.textContent = p.canonical_name + (p.is_deceased ? ' (†)' : ''); if (p.id === focusPersonId) opt.selected = true; sel.appendChild(opt); }});
      if (sorted.length && !sorted.some(p => p.id === focusPersonId)) {{ focusPersonId = sorted[0].id; sel.value = focusPersonId; }}
    }}

    function pnodeHtml(p, roleBadge, conf, isFocus) {{
      if (!p) return '';
      const sexCls = p.sex === 'F' ? 'sex-F' : (p.sex === 'M' ? 'sex-M' : ''), multiCls = p.inventories.length > 1 ? 'multi-inv' : '';
      const life = shortLifespan(p), confHtml = conf != null ? `<span class="badge ${{badgeClass(tierOf(conf))}}">${{conf}}%</span>` : '';
      return `
        <div class="pnode ${{sexCls}} ${{multiCls}} ${{isFocus ? 'is-focus' : ''}} ${{p.id === selectedPersonId ? 'is-selected' : ''}}" onclick="selectPerson('${{p.id}}', false)" ondblclick="focusTreeOn('${{p.id}}')">
          ${{isFocus ? '<div class="focus-pill">★ PESSOA FOCAL</div>' : ''}}
          <div class="pnode-name">${{esc(p.canonical_name)}}${{p.is_deceased ? ' (†)' : ''}}</div>
          <div class="pnode-meta">${{esc(roleBadge || '')}}${{roleBadge && life ? ' • ' : ''}}${{esc(life)}}</div>
          <div class="pnode-actions">${{confHtml}}${{!isFocus ? `<button class="mini-link" onclick="event.stopPropagation(); focusTreeOn('${{p.id}}')">Focar árvore</button>` : '<span class="small" style="color:#fde68a">Centro</span>'}}</div>
        </div>
      `;
    }}

    function renderTreeView() {{
      const container = document.getElementById('treeView'), focusP = peopleById[focusPersonId];
      if (!focusP) {{ container.innerHTML = '<div class="card">Nenhuma pessoa encontrada.</div>'; return; }}
      const kin = getKinship(focusPersonId), minConf = getMinConf();

      let ancestorsHtml = '';
      if (kin.grandparents.length) ancestorsHtml += `<div class="gen-label">Avós</div><div class="gen-row">${{kin.grandparents.map(g => pnodeHtml(g.person, g.label, g.conf, false)).join('')}}</div><div class="v-connector"></div>`;
      if (kin.parents.length) ancestorsHtml += `<div class="gen-label">Pais</div><div class="gen-row">${{kin.parents.map(pa => pnodeHtml(pa.person, pa.label, pa.conf, false)).join('')}}</div><div class="v-connector"></div>`;

      const spousesHtml = kin.spouses.map(sp => `<div class="spouse-link"><span style="color:${{edgeColor(sp.conf)}};">━━ ⚭ ${{sp.conf}}% ━━</span><span class="small">${{esc(sp.label)}}</span></div>${{pnodeHtml(sp.person, sp.label, sp.conf, false)}}`).join('');
      const leftSibsHtml = kin.siblings.length ? `<div class="siblings-side"><div class="gen-label" style="margin:0;">← Irmãos de ${{esc(focusP.canonical_name)}} (${{kin.siblings.length}})</div><div class="siblings-grid">${{kin.siblings.map(sb => pnodeHtml(sb.person, sb.label, sb.conf, false)).join('')}}</div></div><div class="h-connector"></div>` : '';

      const focusAndSpouseIds = new Set([focusPersonId, ...kin.spouses.map(s => s.id)]);
      const rightSibsGroups = [];
      kin.spouses.forEach(sp => {{
        const spSibs = getKinship(sp.id).siblings.filter(sb => !focusAndSpouseIds.has(sb.id));
        if (spSibs.length) rightSibsGroups.push(`<div class="gen-label" style="margin:0;">Irmãos de ${{esc(sp.person.canonical_name)}} (${{spSibs.length}}) →</div><div class="siblings-grid">${{spSibs.map(sb => pnodeHtml(sb.person, sb.label, sb.conf, false)).join('')}}</div>`);
      }});
      const rightSibsHtml = rightSibsGroups.length ? `<div class="h-connector"></div><div class="siblings-side">${{rightSibsGroups.join('<hr style="border:0;border-top:1px solid #334155;width:100%;margin:4px 0;"/>')}}</div>` : '';

      let childrenHtml = '';
      if (kin.children.length) {{
        const groups = new Map(), spouseIds = new Set(kin.spouses.map(s => s.id));
        kin.children.forEach(ch => {{
          let otherParentId = 'desconhecido';
          GRAPH.relations.forEach(r => {{
            if (r.confidence < minConf) return;
            let cand = null;
            if (r.subject_id === ch.id && r.relation_type === 'filho_de' && r.object_id !== focusPersonId) cand = r.object_id;
            if (r.object_id === ch.id && r.relation_type === 'pai_mae_de' && r.subject_id !== focusPersonId) cand = r.subject_id;
            if (cand && spouseIds.has(cand)) otherParentId = cand;
            else if (cand && otherParentId === 'desconhecido') otherParentId = cand;
          }});
          if (!groups.has(otherParentId)) groups.set(otherParentId, []);
          groups.get(otherParentId).push(ch);
        }});
        const groupCards = [...groups.entries()].map(([opId, chList]) => {{
          const opName = opId !== 'desconhecido' && peopleById[opId] ? `Com ${{peopleById[opId].canonical_name}}` : (kin.spouses.length > 1 ? 'Outro vínculo / genitor não especificado' : 'Filhos');
          const chCols = chList.map(ch => {{
            const gkIds = [];
            GRAPH.relations.forEach(r => {{
              if (r.confidence < minConf) return;
              if (r.object_id === ch.id && r.relation_type === 'filho_de' && r.subject_id !== focusPersonId) gkIds.push({{ id: r.subject_id, conf: r.confidence }});
              if (r.subject_id === ch.id && r.relation_type === 'pai_mae_de' && r.object_id !== focusPersonId) gkIds.push({{ id: r.object_id, conf: r.confidence }});
            }});
            const uniqGk = [...new Map(gkIds.map(x => [x.id, x])).values()].filter(x => peopleById[x.id]);
            const gkHtml = uniqGk.length ? `<div class="grandchild-list">${{uniqGk.map(g => pnodeHtml(peopleById[g.id], 'Neto(a)', g.conf, false)).join('')}}</div>` : '';
            return `<div class="child-col">${{pnodeHtml(ch.person, 'Filho(a)', ch.conf, false)}}${{gkHtml}}</div>`;
          }}).join('');
          return `<div class="union-group"><div class="gen-label" style="margin:0;">${{esc(opName)}} (${{chList.length}})</div><div class="gen-row">${{chCols}}</div></div>`;
        }}).join('');
        childrenHtml = `<div class="children-branch"><div class="gen-label">Filhos & Netos (${{kin.children.length}} filhos)</div><div class="gen-row">${{groupCards}}</div></div>`;
      }}

      container.innerHTML = `<div class="tree-canvas" id="treeCanvas" style="transform: scale(${{treeZoom}});">${{ancestorsHtml}}<div class="gen-label">Mesma Geração — Irmãos nas Laterais • Núcleo Focal & Cônjuges no Centro</div><div class="focal-gen-row">${{leftSibsHtml}}<div class="couple-box">${{pnodeHtml(focusP, focusP.roles.slice(0,2).join(', '), null, true)}}${{spousesHtml}}</div>${{rightSibsHtml}}</div>${{kin.children.length ? '<div class="v-connector"></div>' : ''}}${{childrenHtml}}</div>`;
    }}

    function changeTreeZoom(d) {{ treeZoom = Math.max(0.45, Math.min(1.5, +(treeZoom + d).toFixed(2))); document.getElementById('zoomPct').textContent = Math.round(treeZoom*100)+'%'; const c = document.getElementById('treeCanvas'); if (c) c.style.transform = `scale(${{treeZoom}})`; }}
    function resetTreeZoom() {{ treeZoom = 1.0; changeTreeZoom(0); }}
    function focusTreeOn(pid) {{ if (!peopleById[pid]) return; focusPersonId = pid; document.getElementById('focusSelect').value = pid; if (viewMode !== 'tree') setViewMode('tree'); selectPerson(pid, false); renderTreeView(); }}
    function focusGraphOn(pid) {{ if (!peopleById[pid]) return; if (viewMode !== 'graph') setViewMode('graph'); selectPerson(pid, false); if (network && nodesDS && nodesDS.get(pid)) {{ network.selectNodes([pid]); network.focus(pid, {{ scale: 1.05, animation: {{ duration: 350 }} }}); }} }}

    function setViewMode(mode) {{
      viewMode = mode;
      document.getElementById('modeTreeBtn').classList.toggle('active', mode === 'tree');
      document.getElementById('modeGraphBtn').classList.toggle('active', mode === 'graph');
      document.getElementById('treeView').classList.toggle('hidden', mode !== 'tree');
      document.getElementById('network').classList.toggle('hidden', mode !== 'graph');
      document.getElementById('treeFocusControls').classList.toggle('hidden', mode !== 'tree');
      document.getElementById('treeZoomControls').classList.toggle('hidden', mode !== 'tree');
      document.getElementById('graphCenterBtn').classList.toggle('hidden', mode !== 'graph');
      if (mode === 'graph') {{ buildGraph(); const w = document.getElementById('canvasWrap'); if (network && w) {{ network.setSize(w.clientWidth+'px', w.clientHeight+'px'); network.redraw(); }} }}
      else renderTreeView();
    }}

    function buildGraph() {{
      const minConf = getMinConf(), visPeople = getFilteredPeople(), visIds = new Set(visPeople.map(p => p.id));
      const nodes = visPeople.map(p => ({{ id: p.id, label: p.canonical_name + (p.is_deceased ? ' (†)' : ''), shape: 'box', color: {{ background: p.sex === 'F' ? '#831843' : (p.sex === 'M' ? '#1e3a8a' : '#334155'), border: p.inventories.length > 1 ? '#facc15' : (p.needs_human_review ? '#f97316' : '#64748b'), highlight: {{ background: '#0284c7', border: '#fff' }} }}, borderWidth: p.inventories.length > 1 ? 3 : 1.5, font: {{ color: '#f8fafc', size: 12 }} }}));
      const edges = [];
      GRAPH.unions.forEach(u => {{ if (u.confidence >= minConf && visIds.has(u.partner1_id) && visIds.has(u.partner2_id)) edges.push({{ id: u.id, from: u.partner1_id, to: u.partner2_id, label: `união (${{u.confidence}}%)`, color: {{ color: edgeColor(u.confidence) }}, dashes: u.union_type === 'uniao_extraconjugal' || u.confidence < 70, width: 2.5, font: {{ color: '#cbd5e1', size: 10, strokeWidth: 0 }}, metaType: 'union', meta: u }}); }});
      GRAPH.relations.forEach(r => {{ if (r.confidence >= minConf && visIds.has(r.subject_id) && visIds.has(r.object_id)) edges.push({{ id: r.id, from: r.subject_id, to: r.object_id, arrows: 'to', label: `${{r.relation_type}} (${{r.confidence}}%)`, color: {{ color: edgeColor(r.confidence) }}, dashes: r.is_hypothetical_cross_link || r.confidence < 70, width: r.confidence >= 90 ? 2 : 1.4, font: {{ color: '#94a3b8', size: 9, strokeWidth: 0 }}, metaType: 'relation', meta: r }}); }});
      nodesDS = new vis.DataSet(nodes); edgesDS = new vis.DataSet(edges);
      if (!network) {{
        const wrap = document.getElementById('canvasWrap'), container = document.getElementById('network');
        network = new vis.Network(container, {{ nodes: nodesDS, edges: edgesDS }}, {{ autoResize: false, width: wrap.clientWidth+'px', height: wrap.clientHeight+'px', physics: {{ barnesHut: {{ gravitationalConstant: -4500, springLength: 140 }}, stabilization: {{ iterations: 250, updateInterval: 25 }} }}, interaction: {{ hover: true }} }});
        window.addEventListener('resize', () => {{ if (network && wrap && viewMode === 'graph') {{ network.setSize(wrap.clientWidth+'px', wrap.clientHeight+'px'); network.redraw(); }} }});
        network.once('stabilizationIterationsDone', () => network.fit());
        network.on('selectNode', params => selectPerson(params.nodes[0], false));
        network.on('selectEdge', params => {{ if (params.nodes.length > 0) return; const e = edgesDS.get(params.edges[0]); if (e) renderEdge(e); }});
      }} else network.setData({{ nodes: nodesDS, edges: edgesDS }});
    }}

    function selectPerson(pid, pushHist = true) {{
      const p = peopleById[pid]; if (!p) return;
      if (pushHist && selectedPersonId && selectedPersonId !== pid) navHistory.push(selectedPersonId);
      selectedPersonId = pid; renderPerson(p);
      if (viewMode === 'tree') renderTreeView();
      else if (network && nodesDS && nodesDS.get(pid)) network.selectNodes([pid]);
    }}
    function goBackPerson() {{ const prev = navHistory.pop(); if (prev && peopleById[prev]) selectPerson(prev, false); }}

    function kinChipsHtml(title, list) {{
      if (!list || !list.length) return '';
      return `<div class="rel-group-title">${{esc(title)}} (${{list.length}})</div>` + list.map(item => `<button class="rel-chip" onclick="selectPerson('${{item.id}}', true)"><div><strong>${{esc(item.person.canonical_name)}}</strong>${{item.person.is_deceased ? ' (†)' : ''}}<div class="small">${{esc(item.label)}}</div></div><span class="badge ${{badgeClass(tierOf(item.conf))}}">${{item.conf}}%</span></button>`).join('');
    }}

    function renderPerson(p) {{
      const kin = getKinship(p.id);
      const kinHtml = kinChipsHtml('Pais', kin.parents) + kinChipsHtml('Cônjuges / Uniões', kin.spouses) + kinChipsHtml('Filhos', kin.children) + kinChipsHtml('Irmãos / Meios-irmãos', kin.siblings) + kinChipsHtml('Avós', kin.grandparents) + kinChipsHtml('Netos', kin.grandchildren) + kinChipsHtml('Outros graus & vínculos', kin.others) || '<div class="small" style="margin-top:6px;">Nenhuma relação acima do filtro atual.</div>';
      const evts = (p.events || []).map(ev => `<div style="margin-bottom:6px;"><strong>${{esc(ev.event_type_other || ev.event_type)}}</strong> — ${{esc(ev.date_iso_or_approx || ev.date_literal || 's/d')}}<br/><span class="small">${{esc((ev.location || {{}}).local_literal || '')}}</span></div>`).join('') || '<span class="small">Nenhum evento datado.</span>';
      const cites = (p.evidences || []).slice(0, 6).map(e => `<div class="quote"><span class="small">${{esc(e.pdf)}} (pág. ${{e.page}})</span><br/>"${{esc(e.quote)}}"</div>`).join('');
      lastSelectedHtml = `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;"><div style="font-size:15px;font-weight:700;">${{esc(p.canonical_name)}}</div>${{navHistory.length ? '<button class="btn" onclick="goBackPerson()">← Voltar</button>' : ''}}</div>
          <div class="small">ID: ${{p.id}} • Sexo: ${{p.sex}} • ${{p.is_deceased ? 'Falecido(a)' : 'Vivo(a) no auto'}}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;"><button class="mini-link" onclick="focusTreeOn('${{p.id}}')">🌳 Focar Árvore aqui</button><button class="mini-link" onclick="focusGraphOn('${{p.id}}')">🕸️ Localizar no Grafo</button></div>
          ${{p.aliases.length ? `<div class="small" style="margin-top:6px;"><strong>Aliases:</strong> ${{esc(p.aliases.join(', '))}}</div>` : ''}}
          <div class="small" style="margin-top:4px;"><strong>Documentos:</strong> ${{esc(p.inventories.join('; '))}}</div>
          <div class="small" style="margin-top:4px;"><strong>Papéis:</strong> ${{esc(p.roles.join(', '))}}</div>
          ${{p.review_notes.length ? `<div class="small" style="color:#fcd34d;margin-top:6px;"><strong>Notas/Revisão:</strong><br/>${{p.review_notes.map(esc).join('<br/>')}}</div>` : ''}}
        </div>
        <div class="card"><strong>Parentescos & Vínculos (clique para navegar)</strong>${{kinHtml}}</div>
        <div class="card"><strong>Eventos (Datas & Locais)</strong><div style="margin-top:6px;">${{evts}}</div></div>
        <div class="card"><strong>Evidências no OCR</strong>${{cites}}</div>
      `;
      showTab('details');
    }}

    function renderEdge(e) {{
      const m = e.meta;
      const title = e.metaType === 'union' ? `${{m.partner1_name}} ⚭ ${{m.partner2_name}} (${{m.union_type}})` : `${{m.subject_name}} — [${{m.relation_type}}] → ${{m.object_name}}`;
      const cites = (m.evidences || []).map(ev => `<div class="quote"><span class="small">${{esc(ev.pdf)}} (pág. ${{ev.page}})</span><br/>"${{esc(ev.quote)}}"</div>`).join('') || '<span class="small">Inferência sem citação literal única.</span>';
      lastSelectedHtml = `<div class="card"><div style="font-weight:700;">${{esc(title)}}</div><div style="margin:6px 0;"><span class="badge ${{badgeClass(m.confidence_tier)}}">${{m.confidence}}% — ${{esc(m.confidence_tier)}}</span></div>${{m.rationale ? `<div class="small"><strong>Justificativa:</strong> ${{esc(m.rationale)}}</div>` : ''}}</div><div class="card"><strong>Evidências</strong>${{cites}}</div>`;
      showTab('details');
    }}

    function showTab(tab) {{
      currentTab = tab;
      document.querySelectorAll('.tabs .tab-btn').forEach(b => b.classList.remove('active'));
      if (tab === 'details') {{ document.getElementById('tabDetailsBtn').classList.add('active'); document.getElementById('panelContent').innerHTML = lastSelectedHtml; }}
      else if (tab === 'people') {{
        document.getElementById('tabPeopleBtn').classList.add('active');
        const list = getFilteredPeople().sort((a,b) => b.mention_count - a.mention_count);
        document.getElementById('panelContent').innerHTML = `<div class="card"><strong>Lista de Pessoas (${{list.length}})</strong>${{list.map(p => `<button class="rel-chip" onclick="focusTreeOn('${{p.id}}')"><div><strong>${{esc(p.canonical_name)}}</strong>${{p.is_deceased ? ' (†)' : ''}}<div class="small">${{esc(p.inventories.join(', '))}}</div></div><span class="small">${{p.mention_count}}x</span></button>`).join('')}}</div>`;
      }} else if (tab === 'extra') {{
        document.getElementById('tabExtraBtn').classList.add('active');
        document.getElementById('panelContent').innerHTML = `<div class="card"><strong>Escravizados (${{GRAPH.enslaved.length}})</strong>${{GRAPH.enslaved.slice(0,100).map(e => `<div style="margin-top:6px;"><strong>${{esc(e.name)}}</strong> (${{esc(e.ages.join(', ')||'s/ idade')}}) — <span class="small">${{esc(e.pdf)}}</span></div>`).join('')}}</div><div class="card"><strong>Juízo / Terceiros (${{GRAPH.third_parties.length}})</strong>${{GRAPH.third_parties.slice(0,100).map(t => `<div style="margin-top:6px;"><strong>${{esc(t.name)}}</strong> ${{t.era_approx ? `<span class="small">[${{esc(t.era_approx)}}]</span>` : ''}} <span class="small">(${{esc(t.roles.join(', '))}})</span></div>`).join('')}}</div>`;
      }} else {{
        document.getElementById('tabNotesBtn').classList.add('active');
        document.getElementById('panelContent').innerHTML = `<div class="card"><strong>Observações Gerais</strong><ul class="small" style="padding-left:18px;">${{(GRAPH.general_genealogy_notes||[]).map(n => `<li>${{esc(n)}}</li>`).join('')}}</ul></div>`;
      }}
    }}

    function resetView() {{ if (network) network.fit(); }}
    function onFiltersChanged() {{ populateFocusSelect(); if (viewMode === 'tree') renderTreeView(); else buildGraph(); if (currentTab === 'people') showTab('people'); else if (currentTab === 'details' && selectedPersonId && peopleById[selectedPersonId]) renderPerson(peopleById[selectedPersonId]); }}
    document.getElementById('confSlider').addEventListener('input', e => {{ document.getElementById('confVal').textContent = e.target.value + '%'; onFiltersChanged(); }});
    document.getElementById('hideSuspectsChk').addEventListener('change', onFiltersChanged);
    document.getElementById('searchBox').addEventListener('input', onFiltersChanged);
    pdfSelect.addEventListener('change', onFiltersChanged);
    document.getElementById('focusSelect').addEventListener('change', e => focusTreeOn(e.target.value));
    populateFocusSelect(); if (focusPersonId && peopleById[focusPersonId]) renderPerson(peopleById[focusPersonId]); setViewMode('tree');
  </script>
</body>
</html>"""
    out_path.write_text(html_doc, encoding="utf-8")
