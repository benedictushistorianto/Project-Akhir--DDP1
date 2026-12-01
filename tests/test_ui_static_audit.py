"""Uji Suite 8 (Phase 3/4): Audit White-Box UI Cockpit, Repo Hygiene, WCAG AA, & Anti-AI-Slop."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT_DIR / "static"


class TestUIStaticAudit(unittest.TestCase):
    def test_01_index_html_has_zero_external_cdn_links_for_offline_mode(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://', "Tidak boleh ada <script> CDN eksternal.")
        self.assertNotRegex(html, r'<link[^>]+href=["\']https?://', "Tidak boleh ada <link> CDN eksternal.")

    def test_02_js_never_uses_local_storage_and_sanitizes_all_inner_html(self) -> None:
        js_files = sorted((STATIC_DIR / "js").glob("*.js"))
        self.assertGreaterEqual(len(js_files), 6)
        self.assertTrue((STATIC_DIR / "js" / "modals.js").is_file(), "modals.js wajib terpisah dari app.js.")
        self.assertTrue((STATIC_DIR / "js" / "new_conversation.js").is_file(), "new_conversation.js wajib ada.")
        self.assertTrue((STATIC_DIR / "js" / "home_and_folders.js").is_file(), "home_and_folders.js wajib ada.")
        for jsf in js_files:
            txt = jsf.read_text(encoding="utf-8")
            self.assertNotIn("localStorage", txt, msg=f"{jsf.name} tidak boleh memakai localStorage.")
            for match in re.finditer(r"\.innerHTML\s*=([^\n;]+)", txt):
                rhs = match.group(1)
                self.assertIn(
                    "DOMPurify.sanitize",
                    rhs,
                    msg=f"Potensi XSS di {jsf.name}: innerHTML wajib dibungkus DOMPurify.sanitize.",
                )

    def test_03_css_enforces_anti_ai_slop_wcag_aa_and_non_circular_input(self) -> None:
        css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")
        lower = css.lower()
        for banned_hex in ("#6366f1", "#8b5cf6", "#a855f7", "#5865f2"):
            self.assertNotIn(banned_hex, lower, msg=f"Warna AI-slop terlarang ditemukan: {banned_hex}")
        self.assertNotIn("scale(1.05)", lower)
        self.assertIn("prefers-reduced-motion: reduce", lower)
        self.assertIn("ibm plex sans", lower)
        self.assertIn("jetbrains mono", lower)
        self.assertIn("#1f9d8b", lower)
        # Verifikasi token WCAG AA (>= 4.5:1)
        self.assertIn("--status-danger: #e11d48", lower)
        self.assertIn("--text-muted: #8590a2", lower)

        input_css = (STATIC_DIR / "css" / "input.css").read_text(encoding="utf-8")
        self.assertNotIn("./app.css", input_css, "input.css dilarang mengimpor ./app.css (circular overwrite).")
        self.assertTrue((STATIC_DIR / "css" / "cockpit.css").is_file())

    def test_04_visible_ui_js_and_memory_warnings_have_no_em_dash_en_dash_or_emoji(self) -> None:
        targets = [
            STATIC_DIR / "index.html",
            *sorted((STATIC_DIR / "js").glob("*.js")),
            ROOT_DIR / "app" / "engine" / "memory_editor.py",
        ]
        for path in targets:
            txt = path.read_text(encoding="utf-8")
            if path.suffix == ".html":
                txt = re.sub(r"<!--[\s\S]*?-->", "", txt)
            self.assertNotIn("\u2014", txt, msg=f"Em-dash ditemukan di {path.name}.")
            self.assertNotIn("\u2013", txt, msg=f"En-dash ditemukan di {path.name}.")
            self.assertNotIn("\u00b7", txt, msg=f"Middle-dot ditemukan di {path.name}.")
            if path.suffix == ".html":
                self.assertNotRegex(
                    txt,
                    r"[\U0001F300-\U0001FAFF\u2600-\u27BF]",
                    "Emoji fungsional dilarang; gunakan paket ikon SVG Lucide.",
                )

    def test_05_relation_view_uses_bezier_curves_and_triangle_arrows(self) -> None:
        rel_js = (STATIC_DIR / "js" / "relation_view.js").read_text(encoding="utf-8")
        self.assertIn('"curve-style": "bezier"', rel_js)
        self.assertIn('"target-arrow-shape": "triangle"', rel_js)

    def test_06_required_cockpit_legal_and_cloud_privacy_gates_exist(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        required_ids = [
            "scenarioRailList",
            "branchList",
            "anchorList",
            "dagViewport",
            "chatFeed",
            "actionInput",
            "btnSendTurn",
            "btnSessionConfig",
            "btnVerboseToggle",
            "railBtnNewConv",
            "btnSidebarNewConv",
            "railBtnGuide",
            "tcLevelCards",
            "tcCasualGuideBox",
            "modalNewConv",
            "ncLevelCards",
            "btnCreateNewConv",
            "modalGuide",
            "railBtnHome",
            "homeView",
            "homeGreetingTitle",
            "homeQuickInput",
            "btnHomeQuickStart",
            "homeStartersGrid",
            "folderConvTree",
            "btnNewFolder",
            "ncFolderSel",
            "relationCanvas",
            "telemetryChart",
            "modalTc",
            "tcCheckbox",
            "btnAcceptTc",
            "modalImpact",
            "btnConfirmImpact",
            "modalModel",
            "cfgCloudConsentCb",
            "btnScanModels",
            "modalFaq",
        ]
        for rid in required_ids:
            self.assertIn(f'id="{rid}"', html, msg=f"Elemen wajib id='{rid}' hilang dari index.html")
        for ref in ("Healing119.id", "IASC OJK", "CekRekening.id", "UU PDP", "SE Menkominfo"):
            self.assertIn(ref, html)

    def test_07_repo_governance_files_and_offline_vendor_shims_exist(self) -> None:
        for req_file in (
            ROOT_DIR / "LICENSE",
            ROOT_DIR / ".github" / "workflows" / "ci.yml",
            ROOT_DIR / "TERMS.md",
            ROOT_DIR / ".gitignore",
            ROOT_DIR / ".env.example",
            STATIC_DIR / "vendor" / "purify.min.js",
            STATIC_DIR / "vendor" / "marked.min.js",
        ):
            self.assertTrue(req_file.is_file(), msg=f"Berkas wajib hilang: {req_file}")
            self.assertGreater(req_file.stat().st_size, 100)


    def test_08_state_isolation_launcher_vs_workspace_enforced(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")
        app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")

        self.assertIn('data-view="launcher"', html)
        self.assertIn("setAppView", app_js)
        self.assertIn('.cockpit-shell[data-view="launcher"] #rightInspector', css)
        self.assertIn('.cockpit-shell[data-view="launcher"] #leftSidebar', css)
        self.assertIn('.cockpit-shell[data-view="workspace"] #homeView', css)

    def test_09_no_english_wrapper_slop_or_mixed_sidebar_jargon(self) -> None:
        targets = [
            STATIC_DIR / "index.html",
            STATIC_DIR / "js" / "app.js",
            STATIC_DIR / "js" / "home_and_folders.js",
        ]
        forbidden_phrases = (
            "Let's narrate a crazy story",
            "Looking for ideas",
            "Ganti Sapaan",
            "PINNED S1",
            "PINNED S3",
            "ROLLING S2",
            "TICKING CLOCKS",
            "Ticking Clocks",
        )
        for path in targets:
            txt = path.read_text(encoding="utf-8")
            for phrase in forbidden_phrases:
                self.assertNotIn(
                    phrase,
                    txt,
                    msg=f"String slop / bahasa campur-aduk '{phrase}' ditemukan di {path.name}.",
                )

    def test_10_actor_cards_use_details_disclosure_and_empty_folder_is_not_red(self) -> None:
        app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
        hf_js = (STATIC_DIR / "js" / "home_and_folders.js").read_text(encoding="utf-8")

        self.assertIn('createElement("details")', app_js)
        self.assertIn("actor-details", app_js)
        self.assertIn("var(--text-muted)", hf_js)
        self.assertIn("isEmpty", hf_js)

    def test_11_workspace_topbar_uses_actions_dropdown_to_prevent_overlap(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")

        for rid in ("launcherTopbar", "workspaceTopbar", "btnWorkspaceActions", "workspaceActionsMenu", "btnToggleInspectorDesktop"):
            self.assertIn(f'id="{rid}"', html, msg=f"Elemen topbar anti-overlap id='{rid}' hilang.")
        self.assertIn(".actions-dropdown-menu", css)
        self.assertIn('body[data-user-level="casual"] .power-only-pill', css)


    def test_12_stretchable_rail_context_menu_cursor_tooltip_and_macros_page_exist(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")

        self.assertTrue((STATIC_DIR / "js" / "ui_interactions.js").is_file())
        self.assertTrue((STATIC_DIR / "js" / "macros.js").is_file())

        for rid in (
            "scenarioRail",
            "railResizer",
            "sidebarResizer",
            "btnToggleRailStretch",
            "railBtnMacros",
            "macrosTopbar",
            "macrosView",
            "systemMacrosList",
            "customMacrosList",
            "cursorTooltip",
            "contextActionMenu",
            "btnActiveScenarioMenu",
            "cfgHardwareProfile",
            "cfgGpuVram",
            "cfgSystemRam",
            "btnCalcHardwareSpec",
            "cfgMaxInputTokens",
            "cfgMaxOutputTokens",
            "cfgThresholdPct",
            "cfgReasoningBudget",
            "cfgWindowTurns",
            "cfgMaxAnchors",
            "ncHardwareProfile",
            "cfgDisableThreshold",
            "cfgDisableTokenLimits",
            "ncDisableThreshold",
            "ncDisableTokenLimits",
            "homeDraftPreviewCard",
            "btnLauncherTokenCfg",
            "btnMenuTokenCfg",
            "btnTelemetryTokenCfg",
            "btnQuickToggleThreshold",
            "btnComposerCmdHelp",
            "cmdHelperPopover",
            "tokenLimitsSection",
        ):
            self.assertIn(f'id="{rid}"', html, msg=f"Elemen wajib id='{rid}' hilang dari index.html.")

        # Pastikan Percakapan & Folder (folderConvTree) berada di dalam #scenarioRail, bukan di #leftSidebar
        rail_start = html.index('id="scenarioRail"')
        sidebar_start = html.index('id="leftSidebar"')
        folder_tree_pos = html.index('id="folderConvTree"')
        self.assertGreater(folder_tree_pos, rail_start)
        self.assertLess(folder_tree_pos, sidebar_start)

        self.assertIn("--rail-width:", css)
        self.assertIn(".pane-resizer", css)
        self.assertIn(".cursor-tooltip", css)
        self.assertIn(".context-action-menu", css)
        self.assertIn(".macros-view", css)
        api_txt = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
        api_block = api_txt.split("var api = {")[1].split("global.WhenyhhAPI = api;")[0]
        api_keys = re.findall(r"^\s{4}([a-zA-Z0-9_]+)\s*:", api_block, re.MULTILINE)
        self.assertEqual(len(api_keys), len(set(api_keys)), "Duplikat metode di api.js terdeteksi.")
        self.assertIn("fetchScenarioConfig", api_keys)


if __name__ == "__main__":
    unittest.main()
