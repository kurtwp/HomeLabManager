"""Knowledge base: a category sidebar beside the article being read or edited."""

from nicegui import ui

from app.database.db import get_session_direct as get_session
from app.models.documentation import Documentation, DocCategory
from app.pages.layout import page_layout
from app.services.doc_templates import get_template_names, get_template

_CATEGORY_COLOURS = {
    DocCategory.HOWTO: "blue",
    DocCategory.TROUBLESHOOTING: "orange",
    DocCategory.RUNBOOK: "green",
    DocCategory.GENERAL: "grey",
}


def _title(category: DocCategory) -> str:
    return category.value.replace("-", " ").title()


def render_documentation():
    """Render the knowledge base with the recent articles listed."""
    _render_workspace(None)


def render_doc_detail(doc_id: int):
    """Render the knowledge base with one article open."""
    _render_workspace(doc_id)


def _render_workspace(doc_id: int | None):
    page_layout()

    session = get_session()
    docs = session.query(Documentation).order_by(Documentation.updated_at.desc()).all()
    doc = next((d for d in docs if d.id == doc_id), None)

    with ui.column().classes("page-container w-full"):
        ui.label("Knowledge Base").classes("text-3xl font-bold")

        with ui.element("div").classes("split"):
            with ui.card().classes("w-full"):
                ui.button("New Article", icon="add", on_click=lambda: add_dialog.open()) \
                    .props("color=primary no-caps").classes("w-full")
                ui.button("New from Template", icon="description", on_click=lambda: template_dialog.open()) \
                    .props("outline color=primary no-caps").classes("w-full")
                with ui.link(target="/docs").classes("nav-item") as all_link:
                    ui.icon("list")
                    ui.label(f"All articles ({len(docs)})")
                if doc_id is None:
                    all_link.props("aria-current=page")
                for category in DocCategory:
                    mine = [d for d in docs if d.category == category]
                    is_open = doc is not None and doc.category == category
                    with ui.expansion(f"{_title(category)} ({len(mine)})", icon="folder", value=is_open) \
                            .props("dense").classes("w-full nav-group"):
                        for d in mine:
                            with ui.link(target=f"/docs/{d.id}").classes("nav-item") as link:
                                ui.label(d.title).classes("truncate")
                            if d.id == doc_id:
                                link.props("aria-current=page")

            with ui.column().classes("w-full min-w-0 gap-3"):
                if doc:
                    _article(session, doc)
                elif doc_id is not None:
                    ui.label("Article not found").classes("text-xl text-red")
                elif not docs:
                    ui.label("No documentation yet. Create your first article!").classes("text-gray-500")
                else:
                    for d in docs:
                        with ui.card().classes("w-full cursor-pointer").on(
                            "click", lambda i=d.id: ui.navigate.to(f"/docs/{i}")
                        ):
                            with ui.row().classes("items-center gap-2"):
                                ui.badge(_title(d.category)).props(
                                    f"color={_CATEGORY_COLOURS.get(d.category, 'grey')}"
                                )
                                ui.label(d.title).classes("text-lg font-semibold")
                            # Show first 150 chars of body
                            preview = d.body[:150] + "..." if len(d.body) > 150 else d.body
                            ui.label(preview).classes("text-sm text-gray-500")

    # Add article dialog
    with ui.dialog().props("maximized") as add_dialog, ui.card().classes("w-full h-full"):
        ui.label("New Article").classes("text-2xl font-bold mb-2")

        with ui.row().classes("w-full gap-4"):
            title_input = ui.input("Title *", placeholder="Article title").classes("flex-1")
            cat_select = ui.select(
                {c.value: c.value.replace("-", " ").title() for c in DocCategory},
                value=DocCategory.GENERAL.value,
                label="Category",
            ).classes("w-48")

        with ui.tabs().classes("w-full") as tabs:
            edit_tab = ui.tab("Edit")
            preview_tab = ui.tab("Preview")

        with ui.tab_panels(tabs, value=edit_tab).classes("w-full flex-1"):
            with ui.tab_panel(edit_tab):
                body_input = ui.textarea(
                    placeholder="Write your article in Markdown..."
                ).classes("w-full").props('rows="20"')

            with ui.tab_panel(preview_tab):
                markdown_preview = ui.markdown("*Start writing...*").classes("w-full")

        def update_preview():
            markdown_preview.set_content(body_input.value or "*Start writing...*")

        tabs.on("update:model-value", lambda: update_preview())

        def save_article():
            if not title_input.value:
                ui.notify("Title is required", type="warning")
                return
            doc = Documentation(
                title=title_input.value,
                body=body_input.value or "",
                category=DocCategory(cat_select.value),
            )
            session.add(doc)
            session.commit()
            ui.notify("Article saved!", type="positive")
            add_dialog.close()
            ui.navigate.to(f"/docs/{doc.id}")

        with ui.row().classes("justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save_article).props("color=primary")

    # Template selection dialog
    with ui.dialog() as template_dialog, ui.card().classes("w-96"):
        ui.label("New from Template").classes("text-xl font-bold mb-2")
        ui.label("Choose a template to start with:").classes("text-sm text-gray-500 mb-4")

        template_names = get_template_names()
        template_select = ui.select(
            {t: t.replace("-", " ").title() for t in template_names},
            value=template_names[0] if template_names else None,
            label="Template",
        ).classes("w-full")

        def use_template():
            tmpl = get_template(template_select.value)
            if tmpl:
                doc = Documentation(
                    title=tmpl["title"],
                    body=tmpl["body"],
                    category=DocCategory(tmpl["category"]),
                )
                session.add(doc)
                session.commit()
                ui.notify("Article created from template!", type="positive")
                template_dialog.close()
                ui.navigate.to(f"/docs/{doc.id}")

        with ui.row().classes("justify-end gap-2 mt-4"):
            ui.button("Cancel", on_click=template_dialog.close).props("flat")
            ui.button("Create", on_click=use_template).props("color=primary")

    session.close()


def _article(session, doc: Documentation):
    """One article, previewed or edited. The preview shows unsaved edits."""

    def confirm_delete():
        with ui.dialog() as dialog, ui.card():
            ui.label(f"Delete '{doc.title}'?").classes("text-lg font-semibold")

            def delete():
                session.delete(doc)
                session.commit()
                ui.navigate.to("/docs")

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Delete", on_click=delete).props("color=red")
        dialog.on("hide", dialog.delete)
        dialog.open()

    with ui.card().classes("w-full"):
        with ui.row().classes("w-full items-center justify-between gap-2"):
            with ui.row().classes("items-center gap-3"):
                ui.label(doc.title).classes("text-2xl font-bold")
                ui.badge(_title(doc.category)).props(f"color={_CATEGORY_COLOURS.get(doc.category, 'grey')}")
            with ui.row().classes("items-center gap-2"):
                mode = ui.toggle(["Preview", "Edit"], value="Preview").props("no-caps dense unelevated")
                ui.button("Delete", icon="delete", on_click=confirm_delete).props("color=red outline dense no-caps")

        preview = ui.markdown(doc.body).classes("w-full overflow-x-auto")

        with ui.column().classes("w-full") as editor:
            title_edit = ui.input("Title", value=doc.title).classes("w-full")
            body_edit = ui.textarea(value=doc.body).classes("w-full font-mono").props('outlined rows="20"')

            def save_changes():
                if not title_edit.value:
                    ui.notify("Title is required", type="warning")
                    return
                # The page's session is closed once it is built, so attach the article again
                session.add(doc)
                doc.title = title_edit.value
                doc.body = body_edit.value
                session.commit()
                ui.navigate.to(f"/docs/{doc.id}")

            ui.button("Save Changes", icon="save", on_click=save_changes).props("color=primary")
        editor.set_visibility(False)

        def switch():
            editing = mode.value == "Edit"
            editor.set_visibility(editing)
            preview.set_visibility(not editing)
            if not editing:
                preview.set_content(body_edit.value or "")

        mode.on_value_change(switch)
