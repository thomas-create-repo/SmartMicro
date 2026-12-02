from __future__ import annotations


def target_label(args, store=None):
    return target_context(args, store).get("target")


def target_context(args, store=None):
    """Resolve a human target and its stable page position for timeline display."""
    if not isinstance(args, dict):
        return {}
    if args.get("tasks"):
        labels = []
        page_labels = []
        for task in args["tasks"]:
            course = store.find("stage", task.get("stageId", "")) if store else None
            scope = task.get("scope", {})
            if course and scope.get("kind") == "pages":
                pages = course.get("approvedPlan", {}).get("pages", [])
                indexes = {p.get("id"): i + 1 for i, p in enumerate(pages)}
                page_labels.extend(f"P{indexes[page_id]}" for page_id in scope.get("pageIds", []) if page_id in indexes)
            labels.append(
                f"{course['title'] if course else task.get('stageId', '')} · {task.get('work', '')} · {'整课' if scope.get('kind') == 'course' else ', '.join(scope.get('pageIds', []))}"
            )
        context = {"target": "；".join(labels)}
        if page_labels:
            context["pageLabel"] = "/".join(dict.fromkeys(page_labels))
        return context
    if store and args.get("stageId"):
        course = store.find("stage", args["stageId"])
        if course:
            pages = course.get("approvedPlan", {}).get("pages", [])
            page_id = args.get("pageId")
            scene_id = args.get("sceneId")
            operation_scene_ids = [
                op.get("target", {}).get("sceneId")
                for op in args.get("operations", [])
                if isinstance(op, dict) and isinstance(op.get("target"), dict) and op["target"].get("sceneId")
            ]
            scene_ids = [scene_id] if scene_id else operation_scene_ids
            # patch_stage targets a scene; edit_deck and generation tools target a plan slot.
            scene = next(
                (
                    s
                    for s in course.get("scenes", [])
                    if s.get("id") in scene_ids or (page_id and s.get("planPageId") == page_id)
                ),
                None,
            )
            page_id = page_id or (scene or {}).get("planPageId")
            # edit_deck insert carries the new page inside `page`.
            if not page_id and isinstance(args.get("page"), dict):
                page_id = args["page"].get("id")
            page = next((p for p in pages if p.get("id") == page_id), None)
            target = course["title"]
            if page or scene:
                title = (scene or page).get("title", "")
                target += " · " + title if title else ""
                page_ids = [page_id]
                page_ids.extend(
                    s.get("planPageId")
                    for s in course.get("scenes", [])
                    if s.get("id") in scene_ids and s.get("planPageId")
                )
                indexes = {p.get("id"): i + 1 for i, p in enumerate(pages)}
                index = indexes.get(page_id)
                context = {"target": target, "pageTitle": title}
                if index is not None:
                    labels = [f"P{indexes[page]}" for page in dict.fromkeys(page_ids) if page in indexes]
                    context.update(pageIndex=index, pageLabel="/".join(labels))
                return context
            return {"target": target}
    target = " · ".join(str(v) for v in (args.get("stageId"), args.get("sceneId") or args.get("pageId")) if v) or None
    return {"target": target} if target else {}
