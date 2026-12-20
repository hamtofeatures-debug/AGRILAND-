"""
SPORA AI – simple-language farm advisor for AGRILAND.

Answers come from:
  1) Built-in farm knowledge (this file) – clear words for farmers
  2) Your plot data in AGRILAND (soil + suitability) when a plot is selected
  3) Optional external AI providers (Gemini, Groq or Mistral) using the same API shape

Always prefer short sentences and practical steps.
"""

from app.services.suitability_engine import CROP_REQUIREMENTS

try:
    from app.services.spora_web import needs_web, web_advice
    WEB_OK = True
except Exception:
    WEB_OK = False
    def needs_web(message): return False
    def web_advice(message): return {'ok': False, 'advice': '', 'sources': []}


SYSTEM_INTRO = (
    "I am SPORA. I help farmers with soil, crops and land suitability. "
    "I use simple words. Ask me anything about your farm."
)

GREETINGS = (
    "hi", "hello", "hey", "good morning", "good afternoon", "good evening",
    "start", "jambo", "ola", "how are you"
)


def _norm(text: str) -> str:
    return (text or "").strip().lower()


def _simple_crop_name(crop: str) -> str:
    return (crop or "maize").lower()


def _answer_core(message: str, context: dict | None = None) -> dict:
    context = context or {}
    msg = _norm(message)
    plot = context.get("plot") or {}
    soil = context.get("soil") or {}
    assessment = context.get("assessment") or {}
    crop = context.get("crop") or assessment.get("crop") or "Maize"
    crop_l = _simple_crop_name(crop)

    if not msg or msg in GREETINGS:
        name = plot.get("name") or "your farm"
        return {
            "reply": (
                f"{SYSTEM_INTRO}\n\n"
                f"Right now I am looking at: {name}"
                f"{' (your newest parcel)' if context.get('plot_assumed') else ''}.\n"
                f"{STEP_TEXT.get(context.get('next_step'), '')}\n\n"
                "You can ask things like:\n"
                "• Is my soil good?\n"
                "• What does S1 or S2 mean?\n"
                "• How do I improve my land?\n"
                "• Is this land good for maize?"
            ),
            "suggestions": [
                "Is my soil good?",
                "What is S1 S2 S3?",
                f"Is land good for {crop_l}?",
                "How do I improve my land?",
            ],
            "source": "SPORA farm knowledge + your open plot name",
        }

    # ---- data-driven answers: they use the farmer's own parcel, soil, enterprise and investment ----
    step = context.get("next_step")
    cur = (context.get("finance") or {}).get("currency", "UGX")

    if not plot and context.get("plots_count", 0) == 0 and any(k in msg for k in (
            "next step", "what next", "whats next", "what's next", "where am i", "my progress", "get started", "how do i start")):
        return {"reply": "You have no parcel yet.\n\n" + STEP_TEXT["map"], "source": "Your AGRILAND progress",
                "suggestions": ["What is S1 S2 S3?", "How do I improve my land?"], "actions": [_act("map")]}

    if any(k in msg for k in ("next step", "what next", "whats next", "what's next", "where am i", "my progress", "what is left", "what's left", "do next")):
        name = plot.get("name") or "your parcel"
        done = []
        if (context.get("sampling") or {}).get("planned"):
            done.append("sampling plan")
        if soil:
            done.append("soil data")
        if assessment:
            done.append("crop suitability")
        if context.get("enterprise"):
            done.append("enterprise plan")
        if context.get("finance"):
            done.append("investment")
        have = ("Done for " + name + ": " + ", ".join(done) + ".\n\n") if done else f"Parcel: {name}. Nothing else is done yet.\n\n"
        return {"reply": have + STEP_TEXT.get(step, ""), "source": "Your AGRILAND progress for this parcel",
                "suggestions": ["Is my soil good?", "What limits my farm?"], "actions": [_act(step)] if step in STEP_ACTION else []}

    if plot and any(k in msg for k in ("sampling", "sampling point", "how many points", "soilscan", "readings", "my readings")):
        sp = context.get("sampling") or {}
        if not sp.get("planned"):
            text = "There is no sampling plan for this parcel yet.\n\n" + STEP_TEXT["sampling"]
            acts = [_act("sampling")]
        else:
            left = sp["planned"] - sp["visited"]
            text = (f"Sampling plan for {plot.get('name')}: {sp['planned']} points, {sp['visited']} tested"
                    f"{'. All points are done.' if left <= 0 else f', {left} still to do.'}")
            if soil and soil.get("quality_status"):
                text += (f"\nSoil data status: {soil['quality_status']}."
                         " Readings from a calibrated SoilScan taken at the planned point can be verified;"
                         " values typed by hand stay not verified.")
            acts = [_act("sampling")]
        return {"reply": text, "source": "Your sampling plan in AGRILAND", "suggestions": ["Is my soil good?", "What is soil pH?"], "actions": acts}

    if plot and any(k in msg for k in ("verified", "not verified", "trust", "reliable", "accurate", "can i rely")):
        if not soil:
            text = "There is no soil data for this parcel yet, so nothing can be verified.\n\n" + STEP_TEXT["sampling"]
        elif soil.get("quality_status") == "Validated":
            text = ("Your soil data is verified: it comes from calibrated SoilScan readings with plausible values, "
                    "taken at the planned points.")
        else:
            text = ("Your soil data is not verified yet. This happens when values were typed by hand, the device was "
                    "not calibrated, or a reading was taken far from its planned point. "
                    "It is still used, but treat the results as a guide. Re-test with a calibrated SoilScan at each point to verify it.")
        return {"reply": text, "source": "Your soil data status in AGRILAND",
                "suggestions": ["What limits my farm?", "How do I improve my land?"], "actions": [_act("sampling")]}

    if any(k in msg for k in ("passport", "pdf", "share my farm", "land report")):
        if assessment:
            text = ("Your Land Passport for " + (plot.get("name") or "your parcel") + " is ready. It shows the parcel, "
                    "soil data with its verified or not-verified stamp, the crop suitability and a QR code to the PDF.")
        else:
            text = "The Land Passport needs at least one crop suitability result first.\n\n" + STEP_TEXT.get(step or "map", "")
        return {"reply": text, "source": "Your AGRILAND passport", "suggestions": ["Is my soil good?", "What limits my farm?"],
                "actions": [_act("passport")] if assessment else ([_act(step)] if step in STEP_ACTION else [])}

    if plot and any(k in msg for k in ("enterprise", "farm business", "what should i farm", "business plan")):
        ent = context.get("enterprise")
        if ent:
            text = (f"Enterprise plan for {plot.get('name')}: {ent['name']} ({ent['type']}, {ent['system']}).\n"
                    f"Feasibility score: {round(ent['feasibility'])}%." if ent.get("feasibility") is not None else
                    f"Enterprise plan for {plot.get('name')}: {ent['name']} ({ent['type']}, {ent['system']}).")
            acts = [_act("enterprise")]
        elif assessment:
            text = (f"You have not registered an enterprise yet. Your land assessment was {assessment.get('suitability_class')} "
                    f"for {assessment.get('crop')}, so {assessment.get('crop')} production is a natural start.")
            acts = [_act("enterprise")]
        else:
            text = "Run the crop suitability first, then register the enterprise that fits your land."
            acts = [_act("assess")]
        return {"reply": text, "source": "Your enterprise plan in AGRILAND", "suggestions": ["What limits my farm?", "How do I improve my land?"], "actions": acts}

    # Optional public web lookup (filtered, simple language)
    if WEB_OK and needs_web(msg):
        web = web_advice(message)
        if web.get("ok"):
            src_names = ", ".join(
                (s.get("title") or "web")[:40] for s in (web.get("sources") or [])[:3]
            ) or "public web"
            return {
                "reply": web.get("advice") or "",
                "suggestions": [
                    "Is my soil good?",
                    "What is S1 S2 S3?",
                    "How do I improve my land?",
                    "What limits my farm?",
                ],
                "source": "Public web (filtered for farmers) · " + src_names,
                "web_sources": web.get("sources") or [],
            }

    if any(k in msg for k in ("s1", "s2", "s3", "suitability", "class", "good land", "bad land", "what is s1", "what is s2", "what is s3")):
        return {
            "reply": (
                "AGRILAND rates land in 4 simple classes:\n\n"
                "• S1 – Very good land for that crop\n"
                "• S2 – Fair land. You can still farm well with care\n"
                "• S3 – Weak land. You need extra work or inputs\n"
                "• N – Not good for that crop. Choose another crop or improve the land first\n\n"
                "The class is based on water, nutrients, soil type, drainage and pH — not only one number."
            ),
            "suggestions": ["What limits my farm?", "How do I improve my land?", f"{crop_l} needs", "What is soil pH?"],
            "source": "SPORA farm knowledge (FAO land classes explained simply)",
        }

    if any(k in msg for k in ("how suitability", "how do you", "how does", "land quality", "fao", "how you decide", "how is land", "where do you get")):
        return {
            "reply": (
                "Here is how I judge land, in simple steps:\n\n"
                "1. We measure your soil (pH, N, P, K, moisture, texture).\n"
                "2. We turn those into land strengths: water, food for plants, roots, drainage, acidity, erosion.\n"
                "3. We compare that to what your crop needs.\n"
                "4. The weakest point decides the class (S1 to N).\n\n"
                "So if water is the weak point, fix water first."
            ),
            "suggestions": ["What limits my farm?", "Is my soil good?", "How do I improve my land?"],
            "source": "SPORA farm knowledge (same rules as AGRILAND assessment)",
        }

    if "requirement" in msg or msg.endswith(" needs") or ("what does" in msg and "need" in msg) or (crop_l in msg and any(k in msg for k in ("need", "grow", "plant"))):
        return _crop_needs_reply(crop)

    if any(k in msg for k in ("ph", "acid", "lime", "sour soil", "alkaline")):
        ph = soil.get("ph")
        extra = f" Your soil pH is {ph}." if ph is not None else ""
        tip = ""
        if ph is not None:
            if ph < 5.5:
                tip = "\n\nYour soil is a bit acid. Add lime or more compost if you can."
            elif ph > 7.5:
                tip = "\n\nYour soil is a bit alkaline. Add organic matter (compost, manure)."
            else:
                tip = "\n\nYour pH is in a good range for many crops."
        return {
            "reply": (
                f"pH tells you if soil is acid or not.{extra}\n\n"
                "Most crops like pH between 5.5 and 7.0.\n"
                "• Too low (acid) → plants struggle to eat nutrients\n"
                "• Too high → some nutrients get locked"
                f"{tip}"
            ),
            "suggestions": ["Is my soil good?", "Nutrients NPK", "How do I improve my land?"],
            "source": "SPORA farm knowledge" + (" + your soil reading" if ph is not None else ""),
        }

    if any(k in msg for k in ("nutrient", "npk", "nitrogen", "phosphorus", "potassium", "fertiliser", "fertilizer", "manure", "compost", "food for plant")):
        bits = []
        if soil.get("nitrogen") is not None:
            bits.append(f"N {soil['nitrogen']}")
        if soil.get("phosphorus") is not None:
            bits.append(f"P {soil['phosphorus']}")
        if soil.get("potassium") is not None:
            bits.append(f"K {soil['potassium']}")
        recorded = f" Your readings: {', '.join(bits)}." if bits else ""
        return {
            "reply": (
                f"Plants need food from the soil (N, P, K).{recorded}\n\n"
                "• N (nitrogen) – helps green leaves\n"
                "• P (phosphorus) – helps roots and flowers\n"
                "• K (potassium) – helps strength and yield\n\n"
                "Do not guess only. Use your SoilScan or lab numbers. Add compost often. Use fertiliser for the weak nutrient first."
            ),
            "suggestions": ["What is soil pH?", "Is my soil good?", "How do I improve my land?"],
            "source": "SPORA farm knowledge" + (" + your soil reading" if bits else ""),
        }

    if any(k in msg for k in ("moisture", "water", "drought", "rain", "irrigation", "dry", "wet")):
        m = soil.get("moisture")
        extra = f" Your moisture reading is {m}%." if m is not None else ""
        rain = (context.get("climate") or {}).get("rainfall_mm")
        if rain is not None:
            extra += f" Rainfall recorded for this parcel: about {round(rain):,} mm a year."
        return {
            "reply": (
                f"Water in the soil is very important.{extra}\n\n"
                "• Too dry → plants wilt and yield falls\n"
                "• Too wet with poor drainage → roots can rot\n\n"
                "Simple help:\n"
                "• Mulch (dry grass/leaves) to keep water\n"
                "• Compost to hold water better\n"
                "• Choose crops that match your rain\n"
                "• Avoid farming in waterlogged spots for maize and beans"
            ),
            "suggestions": ["Drainage tips", f"{crop_l} needs", "How do I improve my land?"],
            "source": "SPORA farm knowledge" + (" + your soil reading" if m is not None else ""),
        }

    if any(k in msg for k in ("drain", "texture", "clay", "sand", "loam", "waterlog")):
        return {
            "reply": (
                "Soil texture is how the soil feels: sand, loam or clay.\n\n"
                "• Sandy – drains fast, needs more water and organic matter\n"
                "• Loam – usually best for many crops\n"
                "• Clay – holds water, can be hard when dry; good for some rice areas\n\n"
                "If water sits on top after rain, drainage is poor. Raise beds or choose crops that like wetter soil."
            ),
            "suggestions": ["Water in my soil", "Is land good for rice?", "Is land good for maize?"],
            "source": "SPORA farm knowledge",
        }

    if any(k in msg for k in ("my plot", "my land", "my farm", "my soil", "this land", "this farm", "limit", "problem", "weak", "is my soil good", "is my land")):
        if assessment.get("suitability_class"):
            klass = assessment.get("suitability_class")
            lim = (assessment.get("most_limiting") or "not clear yet").replace("_", " ")
            score = assessment.get("score", "—")
            plain = {
                "S1": "Your land looks very good for this crop.",
                "S2": "Your land is fair. You can farm it with some extra care.",
                "S3": "Your land is weak for this crop. Improve it or expect lower yield.",
                "N": "This land is not good for this crop right now.",
            }.get(klass, "Check the assessment screen for details.")
            return {
                "reply": (
                    f"{plain}\n\n"
                    f"Class: {klass} (score {score})\n"
                    f"Crop: {assessment.get('crop', crop)}\n"
                    f"Main weak point: {lim}\n\n"
                    f"{assessment.get('recommendations') or 'Open Assess to see full advice.'}"
                ),
                "suggestions": ["How do I improve my land?", "What is S1 S2 S3?", f"{crop_l} needs"],
                "source": "Your AGRILAND assessment for this plot",
                "actions": [{"label": "Open crop results", "view": "assess"}],
            }
        if soil:
            return {
                "reply": (
                    "I can see soil numbers for this farm, but no full assessment yet.\n\n"
                    "Go to Assess, choose a crop, and run assessment. Then ask me again — I will tell you the class and the main weak point."
                ),
                "suggestions": ["What is S1 S2 S3?", "Is my soil good?", "What is soil pH?"],
                "source": "Your soil data in AGRILAND (assessment not run yet)",
            }
        return {
            "reply": (
                "I do not have soil or assessment data for a selected farm yet.\n\n"
                "1. Map and save your land\n"
                "2. Enter soil readings\n"
                "3. Run assessment\n\n"
                "Then I can talk about YOUR farm, not only general advice."
            ),
            "suggestions": ["What is S1 S2 S3?", "How do I improve my land?", "What is soil pH?"],
            "source": "SPORA farm knowledge (no plot data loaded yet)",
        }

    if any(k in msg for k in ("improve", "fix", "better", "amend", "what should i do", "help my", "advice")):
        return {
            "reply": (
                "Simple order of work on weak land:\n\n"
                "1. Find the main weak point (after assessment).\n"
                "2. If pH is wrong → lime (if acid) or more compost.\n"
                "3. If nutrients are low → compost + the right fertiliser.\n"
                "4. If water is low → mulch, water harvesting, drought-tolerant varieties.\n"
                "5. If water stays too long → better drainage or different crop.\n\n"
                "Do one main fix at a time. Measure soil again after a season."
            ),
            "suggestions": ["What limits my farm?", "What is soil pH?", "Nutrients NPK"],
            "source": "SPORA farm knowledge (practical steps)",
        }

    if context.get("finance") and any(k in msg for k in ("invest", "roi", "cost", "profit", "payback", "money", "finance", "earn", "return")):
        f = context["finance"]
        roi, pb = f.get("roi_percent"), f.get("payback_years")
        verdict = ("This looks worth doing." if (roi or 0) >= 25 and pb and 0 < pb <= 3 else
                   "Go carefully: the return is positive but modest." if (roi or 0) > 0 else
                   "At these numbers the money does not work. Improve the land or try another crop first.")
        return {
            "reply": (f"{assessment.get('crop', crop)} on {plot.get('name', 'your parcel')} (class {assessment.get('suitability_class', '—')}):\n"
                      f"• Total investment: {_money(f.get('total_investment'), cur)}\n"
                      f"• Expected revenue: {_money(f.get('projected_revenue'), cur)}\n"
                      f"• Net profit: {_money(f.get('net_profit'), cur)}\n"
                      f"• ROI: {round(roi)}%{f', payback about {pb} years' if pb else ''}\n\n{verdict}\n\n"
                      "These are benchmark estimates. Check real local prices before you commit money."),
            "suggestions": ["What limits my farm?", "How do I improve my land?"],
            "source": "Your investment calculation in AGRILAND",
            "actions": [_act("investment")],
        }

    if any(k in msg for k in ("invest", "roi", "cost", "profit", "payback", "money", "finance", "earn", "price")):
        return {
            "reply": (
                "AGRILAND estimates money in simple parts:\n"
                "land prep + seed/inputs + labour + tools.\n\n"
                "If land class is S2, S3 or N, expected yield is lower — so profit can fall.\n\n"
                "Improving the weak soil point can improve both harvest and money. Treat the numbers as a plan, then check real local prices."
            ),
            "suggestions": ["What limits my farm?", "How do I improve my land?", "What is S1 S2 S3?"],
            "source": "SPORA farm knowledge + AGRILAND investment ideas",
            "actions": [_act("investment")],
        }

    if any(k in msg for k in ("plant", "season", "when to", "seed", "weed", "pest")):
        return {
            "reply": (
                "General farm tips (always check local extension officers too):\n\n"
                "• Plant with reliable rains for your area\n"
                "• Use healthy seed\n"
                "• Weed early while plants are small\n"
                "• Watch for pests after germination\n"
                "• Keep soil covered with mulch where you can\n\n"
                "For YOUR field, soil test + suitability class is the best guide."
            ),
            "suggestions": ["Is my soil good?", f"{crop_l} needs", "How do I improve my land?"],
            "source": "SPORA farm knowledge",
        }

    if any(k in msg for k in ("who are you", "what are you", "about spora", "your name")):
        return {
            "reply": (
                "I am SPORA, the farm helper inside AGRILAND.\n\n"
                "I answer in simple words for farmers.\n"
                "My answers come from farm knowledge built into AGRILAND, and from your soil and assessment data when you have saved them.\n\n"
                "You need a login to use me so your chats can be saved."
            ),
            "suggestions": ["Is my soil good?", "What is S1 S2 S3?", "How do I improve my land?"],
            "source": "SPORA system message",
        }

    return {
        "reply": (
            "I want to help in simple words.\n\n"
            "Try asking:\n"
            "• Is my soil good?\n"
            "• What is S1 S2 S3?\n"
            "• How do I improve my land?\n"
            "• Is land good for maize?\n\n"
            "If you already ran assessment, ask: What limits my farm?"
        ),
        "suggestions": ["Is my soil good?", "What is S1 S2 S3?", "How do I improve my land?", f"Is land good for {crop_l}?"],
        "source": "SPORA farm knowledge",
    }


# ---- links from SPORA into the app screens (the journey, in Master Package order) ----
STEP_ACTION = {
    'map': ('Map a parcel', 'map'),
    'sampling': ('Open sampling plan', 'sampling'),
    'soil': ('Record soil readings', 'sampling'),
    'assess': ('Run crop suitability', 'assess'),
    'enterprise': ('Plan your enterprise', 'enterprise'),
    'investment': ('Calculate investment', 'investment'),
    'passport': ('Open Land Passport', 'passport'),
}
STEP_TEXT = {
    'map': 'Map your land first: walk the corners or tap them on the map, then save the parcel.',
    'sampling': 'Next: generate the sampling plan, then test the soil at each point (SoilScan) or type the soil details.',
    'soil': 'Next: take a SoilScan reading at each sampling point, or enter the soil details by hand.',
    'assess': 'Next: run the crop suitability to see the class (S1 to N) and the main weak point.',
    'enterprise': 'Next: register your enterprise plan (what business will run on this land).',
    'investment': 'Next: calculate the investment (cost, income, profit and payback).',
    'passport': 'All steps are done. Open the Land Passport to download or share it.',
}


def _act(view_key):
    label, view = STEP_ACTION[view_key]
    return {'label': label, 'view': view}


def _money(value, currency='UGX'):
    return 'not available' if value is None else f"{currency} {round(value):,}"


def answer(message: str, context: dict | None = None) -> dict:
    """Answer in simple words, then attach buttons that open the right AGRILAND screen."""
    context = context or {}
    result = dict(_answer_core(message, context))
    actions = [a for a in (result.get('actions') or []) if a.get('view')]
    step = context.get('next_step')
    if step in STEP_ACTION:
        actions.append(_act(step))
    seen, final = set(), []
    for a in actions:
        if a['view'] not in seen:
            seen.add(a['view'])
            final.append(a)
    result['actions'] = final[:3]
    return result


def _crop_needs_reply(crop: str) -> dict:
    crop = crop if crop in CROP_REQUIREMENTS else "Maize"
    tips = {
        "Maize": "Maize likes moderate water, fair nutrients, and soil that is not too acid. Avoid long waterlogging.",
        "Soybeans": "Soybeans like moderate water and good phosphorus. Avoid very poor drainage.",
        "Beans": "Beans like moderate water and soils that are not too heavy or too acid.",
        "Rice": "Rice needs more water and can accept wetter soils than maize.",
        "Robusta Coffee": "Coffee likes deep soil, steady moisture, and good potassium. Avoid poor drainage.",
        "Wheat": "Wheat likes cool seasons where available, moderate water, and balanced nutrients.",
        "Cassava": "Cassava can handle poorer soils better than maize, but still needs decent drainage.",
    }
    return {
        "reply": (
            f"Simple needs for {crop}:\n\n"
            f"{tips.get(crop, 'Match the crop to water, nutrients and soil type.')}\n\n"
            "Run assessment on your plot to see S1–N for this crop on YOUR land."
        ),
        "suggestions": ["What limits my farm?", "Is my soil good?", "How do I improve my land?"],
        "source": f"SPORA farm knowledge ({crop} guide)",
    }
