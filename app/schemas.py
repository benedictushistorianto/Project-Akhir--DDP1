"""Kontrak data Pydantic v2 bersama untuk Whenyhh.ai.

Catatan penting lintas-provider (Ollama, LM Studio, Groq, Gemini, OpenRouter):
- Model output LLM (ActorStateDelta, RelationDelta, TurnResponse) memakai
  ConfigDict(extra="forbid") TANPA constraint minimum/maximum/maxLength di
  level JSON Schema agar kompatibel penuh dengan strict decoding lintas API.
- Seluruh pemangkasan rentang (clamping) ditegakkan secara deterministik di
  @field_validator Python.
"""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


SegmentType = Literal["umum", "kebijakan", "kreator"]
LLMProvider = Literal["ollama", "lmstudio", "groq", "gemini", "openrouter", "custom", "mock"]
PlayMode = Literal["prose", "rp", "persona", "tutor"]
UserLevel = Literal["casual", "power", "developer"]
EffortLevel = Literal["low", "medium", "high", "xhigh", "max"]
PovType = Literal["second", "third", "first", "omni"]
ResponseLength = Literal["short", "medium", "long"]
StoryLanguage = Literal["id", "en", "bilingual"]
HardwareProfile = Literal[
    "cpu_low",
    "vram_8gb",
    "vram_12gb",
    "vram_16gb",
    "vram_24gb",
    "vram_48gb_plus",
    "custom_pc",
]


# ---------------------------------------------------------------------------
# 1. Kontrak Structured Output dari LLM (Delta-Only, Tanpa Changelog)
# ---------------------------------------------------------------------------

class ActorStateDelta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str = Field(..., description="ID aktor terdaftar di actor_cores.")
    location: str = Field(..., description="Lokasi terbaru aktor pada adegan ini.")
    mood: int = Field(..., description="Suasana hati: 1 (tertekan), 2 (netral), 3 (optimis).")
    energy_delta: int = Field(..., description="Perubahan energi/stamina (-2 sampai +2).")
    safety_delta: int = Field(..., description="Perubahan rasa aman (-2 sampai +2).")
    social_delta: int = Field(..., description="Perubahan kondisi sosial (-2 sampai +2).")
    short_goal: str = Field(..., description="Tujuan jangka pendek terbaru aktor.")

    @field_validator("mood")
    @classmethod
    def clamp_mood(cls, v: int) -> int:
        return max(1, min(3, int(v)))

    @field_validator("energy_delta", "safety_delta", "social_delta")
    @classmethod
    def clamp_step(cls, v: int) -> int:
        return max(-2, min(2, int(v)))

    @field_validator("location", "short_goal")
    @classmethod
    def trim_short_text(cls, v: str) -> str:
        return v.strip()[:120]


class RelationDelta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_actor_id: str = Field(..., description="ID aktor yang merasakan perubahan sikap.")
    target_actor_id: str = Field(..., description="ID aktor yang menjadi objek sikap.")
    trust_delta: int = Field(..., description="Perubahan kepercayaan searah (-2 sampai +2).")
    affinity_delta: int = Field(..., description="Perubahan kedekatan searah (-2 sampai +2).")
    tension_delta: int = Field(..., description="Perubahan ketegangan searah (-2 sampai +2).")
    relation_tag: str = Field(..., description="Label singkat hubungan (maks 40 karakter).")

    @field_validator("trust_delta", "affinity_delta", "tension_delta")
    @classmethod
    def clamp_rel_step(cls, v: int) -> int:
        return max(-2, min(2, int(v)))

    @field_validator("relation_tag")
    @classmethod
    def trim_relation_tag(cls, v: str) -> str:
        return v.strip()[:40]


class TurnResponse(BaseModel):
    """Keluaran JSON wajib dari LLM pada setiap giliran simulasi."""

    model_config = ConfigDict(extra="forbid")

    narrative: str = Field(..., description="Prosa adegan Bahasa Indonesia alami (120-220 kata).")
    actor_deltas: list[ActorStateDelta] = Field(
        ..., description="Daftar perubahan kondisi aktor yang hadir pada adegan."
    )
    relation_deltas: list[RelationDelta] = Field(
        ..., description="Daftar perubahan relasi berarah asimetris (A -> B)."
    )
    new_anchor: str | None = Field(
        None,
        description="Fakta kausal permanen baru (maks 18 kata) jika terjadi peristiwa besar, atau null.",
    )
    updated_arc_summary: str = Field(
        ..., description="Ringkasan alur cerita terbaru (maks 120 kata)."
    )
    suggested_choices: list[str] = Field(
        ..., description="Tiga pilihan aksi lanjutan bercabang."
    )

    @field_validator("new_anchor")
    @classmethod
    def normalize_anchor(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        words = cleaned.split()
        return " ".join(words[:18])

    @field_validator("suggested_choices")
    @classmethod
    def normalize_choices(cls, v: list[str]) -> list[str]:
        cleaned = [item.strip()[:140] for item in v if item and item.strip()]
        return cleaned[:3]


# ---------------------------------------------------------------------------
# 2. Konfigurasi LLM (Tanpa API Key Persisten)
# ---------------------------------------------------------------------------

class LLMConfig(BaseModel):
    """Konfigurasi runtime LLM, batas token, threshold, & profil PC. Tanpa API Key."""

    model_config = ConfigDict(extra="forbid")

    provider: LLMProvider = "ollama"
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = "qwen2.5:7b"
    temperature: float = 0.7
    num_ctx: int = 4096
    disable_thinking: bool = True
    max_input_tokens: int = 2200
    max_output_tokens: int = 1024
    reasoning_budget: int = 384
    token_warning_threshold_pct: int = 85
    token_threshold_enabled: bool = True
    enforce_token_limit: bool = True
    sliding_window_turns: int = 2
    max_anchors: int = 10
    hardware_profile: HardwareProfile = "vram_8gb"
    gpu_vram_gb: int = 8
    system_ram_gb: int = 16

    @field_validator("temperature")
    @classmethod
    def clamp_temperature(cls, v: float) -> float:
        return max(0.0, min(1.5, float(v)))

    @field_validator("num_ctx")
    @classmethod
    def clamp_num_ctx(cls, v: int) -> int:
        return max(2048, min(131072, int(v)))

    @field_validator("max_input_tokens")
    @classmethod
    def clamp_max_input(cls, v: int) -> int:
        return max(1200, min(32768, int(v)))

    @field_validator("max_output_tokens")
    @classmethod
    def clamp_max_output(cls, v: int) -> int:
        return max(256, min(16384, int(v)))

    @field_validator("reasoning_budget")
    @classmethod
    def clamp_reasoning_budget(cls, v: int) -> int:
        return max(0, min(8192, int(v)))

    @field_validator("token_warning_threshold_pct")
    @classmethod
    def clamp_threshold_pct(cls, v: int) -> int:
        iv = int(v)
        if iv <= 0:
            return 0
        return max(50, min(99, iv))

    @field_validator("sliding_window_turns")
    @classmethod
    def clamp_window_turns(cls, v: int) -> int:
        return max(1, min(12, int(v)))

    @field_validator("max_anchors")
    @classmethod
    def clamp_max_anchors(cls, v: int) -> int:
        return max(5, min(40, int(v)))

    @field_validator("gpu_vram_gb")
    @classmethod
    def clamp_vram(cls, v: int) -> int:
        return max(0, min(256, int(v)))

    @field_validator("system_ram_gb")
    @classmethod
    def clamp_ram(cls, v: int) -> int:
        return max(4, min(1024, int(v)))


# ---------------------------------------------------------------------------
# 3. DTO Basis Data, Graf Git-DAG, dan Kontrak Endpoint REST
# ---------------------------------------------------------------------------

class ActorCoreDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str
    scenario_id: str
    name: str
    role: str
    core_identity: str
    voice_anchor: str


class ActorNeedsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    energy: int = 3
    safety: int = 3
    social: int = 3

    @field_validator("energy", "safety", "social")
    @classmethod
    def clamp_need(cls, v: int) -> int:
        return max(1, min(5, int(v)))


class ActorStateDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    actor_id: str
    location: str
    mood: int
    needs: ActorNeedsDTO
    short_goal: str

    @field_validator("mood")
    @classmethod
    def clamp_mood(cls, v: int) -> int:
        return max(1, min(3, int(v)))


class RelationEdgeDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    source_actor_id: str
    target_actor_id: str
    trust: int
    affinity: int
    tension: int
    relation_tag: str = ""

    @field_validator("trust", "affinity")
    @classmethod
    def clamp_signed_rel(cls, v: int) -> int:
        return max(-5, min(5, int(v)))

    @field_validator("tension")
    @classmethod
    def clamp_tension(cls, v: int) -> int:
        return max(0, min(5, int(v)))


class CausalAnchorDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anchor_id: str
    scenario_id: str
    origin_node_id: str
    anchor_text: str
    severity: int = 2
    is_active: bool = True

    @field_validator("severity")
    @classmethod
    def clamp_severity(cls, v: int) -> int:
        return max(1, min(3, int(v)))


class BranchDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch_id: str
    scenario_id: str
    name: str
    head_node_id: str | None = None
    parent_branch_id: str | None = None
    forked_from_node_id: str | None = None
    created_at: str


class NodeDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    scenario_id: str
    branch_id: str
    parent_id: str | None = None
    turn_index: int
    user_action: str
    narrative_text: str
    arc_summary: str = ""
    ticking_clocks: dict[str, int] = Field(default_factory=dict)
    sim_pulse_seed: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    is_fallback: bool = False
    created_at: str


class ScenarioSummaryDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    title: str
    segment: SegmentType
    premise: str
    created_at: str
    folder_id: str | None = None


class GraphPayload(BaseModel):
    """Payload terpadu untuk merender Cockpit 3-Pane (DAG, Relasi, State, Telemetri)."""

    model_config = ConfigDict(extra="forbid")

    scenario: ScenarioSummaryDTO
    active_branch_id: str
    head_node_id: str
    branches: list[BranchDTO]
    nodes: list[NodeDTO]
    actor_cores: list[ActorCoreDTO]
    actor_states: list[ActorStateDTO]
    relation_edges: list[RelationEdgeDTO]
    causal_anchors: list[CausalAnchorDTO]


class VerboseStepDTO(BaseModel):
    """Satu langkah eksekusi pada jejak verbose per giliran."""

    model_config = ConfigDict(extra="forbid")

    step: str
    label: str
    status: Literal["ok", "warn", "fallback", "error"] = "ok"
    duration_ms: int = 0
    detail: str = ""


class VerboseTraceDTO(BaseModel):
    """Telemetri rigor lengkap untuk inspeksi mode verbose (khususnya model lokal)."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    base_url: str
    response_format_mode: str = "json_schema"
    static_tokens: int = 0
    dynamic_tokens: int = 0
    total_input_tokens: int = 0
    input_ceiling: int = 2200
    warning_threshold_tokens: int = 1870
    threshold_enabled: bool = True
    token_limit_enforced: bool = True
    threshold_exceeded: bool = False
    static_prefix_hash: str = ""
    anchors_included: int = 0
    pinned_anchors_included: int = 0
    recalled_snippets_included: int = 0
    sim_pulse_level: str = "tenang"
    reasoning_tokens: int = 0
    output_tokens: int = 0
    tokens_per_sec: float = 0.0
    ttft_ms: int = 0
    total_latency_ms: int = 0
    attempts: int = 1
    repaired_layer2: bool = False
    is_fallback: bool = False
    reasoning_excerpt: str = ""
    steps: list[VerboseStepDTO] = Field(default_factory=list)


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    branch_id: str
    parent_node_id: str
    user_action: str
    llm_config: LLMConfig = Field(default_factory=LLMConfig)
    user_level: UserLevel = "casual"
    play_mode: PlayMode = "prose"
    sim_enabled: bool = True
    sim_intensity: int = 5
    effort: EffortLevel = "medium"
    pov: PovType = "second"
    pace: int = 3
    response_length: ResponseLength = "medium"
    language: StoryLanguage = "id"
    boundaries: str = ""
    show_choices: bool = True
    verbose: bool = True
    rp_id: str | None = None
    pov_char_id: str | None = None
    needs_enabled: bool = True
    rel_axes: Literal["core", "extended"] = "core"
    gloss_mode: Literal["off", "assist", "full"] = "off"
    sim_hold_once: bool = False
    sim_force_twist: bool = False

    @field_validator("user_action")
    @classmethod
    def validate_action_nonempty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("user_action tidak boleh kosong.")
        return cleaned[:1000]

    @field_validator("sim_intensity")
    @classmethod
    def clamp_sim_intensity(cls, v: int) -> int:
        return max(1, min(10, int(v)))

    @field_validator("pace")
    @classmethod
    def clamp_pace(cls, v: int) -> int:
        return max(1, min(5, int(v)))

    @field_validator("boundaries")
    @classmethod
    def trim_boundaries(cls, v: str) -> str:
        return (v or "").strip()[:300]


class TurnExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node: NodeDTO
    suggested_choices: list[str]
    actor_states: list[ActorStateDTO]
    relation_edges: list[RelationEdgeDTO]
    causal_anchors: list[CausalAnchorDTO]
    fallback_notice: str | None = None
    verbose_trace: VerboseTraceDTO | None = None


class ForkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    from_node_id: str
    new_branch_name: str

    @field_validator("new_branch_name")
    @classmethod
    def clean_branch_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Nama cabang baru tidak boleh kosong.")
        return cleaned[:48]


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    target_node_id: str
    branch_id: str | None = None


class LLMTestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    provider: LLMProvider
    model: str
    latency_ms: int
    message: str
# ---------------------------------------------------------------------------
# 4. Kontrak Memory Editor & Operasi Git Cabang (Dry-Run Impact Preview + Confirm)
# ---------------------------------------------------------------------------

ImpactRiskLevel = Literal["info", "warning", "danger"]
MergeStrategy = Literal["prefer_source", "prefer_target", "combine_anchors_only"]


class MemoryImpactPreview(BaseModel):
    """Pratinjau dampak deterministik sebelum pengguna mengonfirmasi mutasi memori/cabang."""

    model_config = ConfigDict(extra="forbid")

    action: str
    risk_level: ImpactRiskLevel
    can_execute: bool
    summary: str
    warnings: list[str] = Field(default_factory=list)
    consequences: list[str] = Field(default_factory=list)
    affected_branches: list[str] = Field(default_factory=list)
    affected_node_ids: list[str] = Field(default_factory=list)
    affected_anchor_texts: list[str] = Field(default_factory=list)
    state_diffs: list[str] = Field(default_factory=list)
    relation_diffs: list[str] = Field(default_factory=list)
    requires_confirmation: bool = True


class ActorCoreEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    role: str | None = None
    core_identity: str | None = None
    voice_anchor: str | None = None
    confirm: bool = False


class AnchorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    origin_node_id: str
    anchor_text: str
    severity: int = 3
    confirm: bool = False

    @field_validator("anchor_text")
    @classmethod
    def validate_anchor_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("anchor_text tidak boleh kosong.")
        return " ".join(cleaned.split()[:18])

    @field_validator("severity")
    @classmethod
    def clamp_sev(cls, v: int) -> int:
        return max(1, min(3, int(v)))


class AnchorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anchor_text: str | None = None
    severity: int | None = None
    is_active: bool | None = None
    confirm: bool = False

    @field_validator("anchor_text")
    @classmethod
    def validate_opt_anchor_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("anchor_text tidak boleh kosong.")
        return " ".join(cleaned.split()[:18])

    @field_validator("severity")
    @classmethod
    def clamp_opt_sev(cls, v: int | None) -> int | None:
        if v is None:
            return None
        return max(1, min(3, int(v)))


class ManualActorStateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str
    location: str
    mood: int
    needs: ActorNeedsDTO
    short_goal: str

    @field_validator("mood")
    @classmethod
    def clamp_m(cls, v: int) -> int:
        return max(1, min(3, int(v)))


class ManualRelationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_actor_id: str
    target_actor_id: str
    trust: int
    affinity: int
    tension: int
    relation_tag: str = ""

    @field_validator("trust", "affinity")
    @classmethod
    def clamp_s(cls, v: int) -> int:
        return max(-5, min(5, int(v)))

    @field_validator("tension")
    @classmethod
    def clamp_t(cls, v: int) -> int:
        return max(0, min(5, int(v)))


class ManualStateOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    branch_id: str
    parent_node_id: str
    reason: str = "Suntingan memori manual oleh pengguna"
    actor_states: list[ManualActorStateInput] = Field(default_factory=list)
    relation_edges: list[ManualRelationInput] = Field(default_factory=list)
    arc_summary: str | None = None
    ticking_clocks: dict[str, int] | None = None
    confirm: bool = False


class BranchDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    branch_id: str
    confirm: bool = False


class BranchMergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    source_branch_id: str
    target_branch_id: str
    strategy: MergeStrategy = "prefer_source"
    confirm: bool = False


class MemoryMutationResponse(BaseModel):
    """Respons seragam untuk operasi sunting/hapus/merge: pratinjau dulu, baru eksekusi."""

    model_config = ConfigDict(extra="forbid")

    executed: bool
    preview: MemoryImpactPreview
    result_node_id: str | None = None
    graph: GraphPayload | None = None
# ---------------------------------------------------------------------------
# 5. Kontrak Pembuatan Percakapan / Skenario Baru (Config Awal Lengkap)
# ---------------------------------------------------------------------------

class NewActorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str | None = None
    name: str
    role: str = "Karakter Pendukung"
    core_identity: str = "Memiliki motivasi realistis dan bereaksi sesuai bukti percakapan."
    voice_anchor: str = "Alami, lugas, dan kontekstual."
    location: str = "Lokasi Pembuka"
    short_goal: str = "Mencapai kesepakatan terbaik pada situasi ini."
    mood: int = 2
    energy: int = 4
    safety: int = 3
    social: int = 3

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()[:80]
        if not cleaned:
            raise ValueError("Nama aktor tidak boleh kosong.")
        return cleaned

    @field_validator("role")
    @classmethod
    def clean_role(cls, v: str) -> str:
        return (v or "Karakter Pendukung").strip()[:100]

    @field_validator("core_identity")
    @classmethod
    def clean_identity(cls, v: str) -> str:
        return (v or "Memiliki motivasi realistis.").strip()[:300]

    @field_validator("voice_anchor")
    @classmethod
    def clean_voice(cls, v: str) -> str:
        return (v or "Alami dan kontekstual.").strip()[:200]

    @field_validator("location", "short_goal")
    @classmethod
    def clean_loc_goal(cls, v: str) -> str:
        return (v or "").strip()[:120]

    @field_validator("mood")
    @classmethod
    def clamp_actor_mood(cls, v: int) -> int:
        return max(1, min(3, int(v)))

    @field_validator("energy", "safety", "social")
    @classmethod
    def clamp_actor_needs(cls, v: int) -> int:
        return max(1, min(5, int(v)))


class NewRelationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_actor_id: str
    target_actor_id: str
    trust: int = 0
    affinity: int = 0
    tension: int = 1
    relation_tag: str = "netral"

    @field_validator("trust", "affinity")
    @classmethod
    def clamp_rel_signed(cls, v: int) -> int:
        return max(-5, min(5, int(v)))

    @field_validator("tension")
    @classmethod
    def clamp_rel_tension(cls, v: int) -> int:
        return max(0, min(5, int(v)))

    @field_validator("relation_tag")
    @classmethod
    def clean_tag(cls, v: str) -> str:
        return (v or "netral").strip()[:40]


class ScenarioCreateRequest(BaseModel):
    """Payload pembuatan percakapan / skenario baru dari wizard konfigurasi awal."""

    model_config = ConfigDict(extra="forbid")

    title: str
    segment: SegmentType = "umum"
    premise: str
    world_rules: str = ""
    opening_narrative: str = ""
    opening_arc_summary: str = ""
    actors: list[NewActorInput] = Field(default_factory=list)
    initial_relations: list[NewRelationInput] = Field(default_factory=list)
    initial_anchors: list[str] = Field(default_factory=list)
    ticking_clocks: dict[str, int] = Field(default_factory=dict)
    rng_seed: int | None = None
    folder_id: str | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        cleaned = v.strip()[:120]
        if not cleaned:
            raise ValueError("Judul percakapan tidak boleh kosong.")
        return cleaned

    @field_validator("premise")
    @classmethod
    def clean_premise(cls, v: str) -> str:
        cleaned = v.strip()[:1500]
        if not cleaned:
            raise ValueError("Premis awal tidak boleh kosong.")
        return cleaned

    @field_validator("world_rules")
    @classmethod
    def clean_rules(cls, v: str) -> str:
        return (v or "").strip()[:1200]

    @field_validator("opening_narrative")
    @classmethod
    def clean_opening(cls, v: str) -> str:
        return (v or "").strip()[:2500]
# ---------------------------------------------------------------------------
# 6. Kontrak Folderisasi Percakapan (Conversation Folders)
# ---------------------------------------------------------------------------

class FolderDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder_id: str
    name: str
    color: str = "#2DD4BF"
    is_collapsed: bool = False
    sort_order: int = 0
    created_at: str


class FolderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    color: str = "#2DD4BF"

    @field_validator("name")
    @classmethod
    def clean_folder_name(cls, v: str) -> str:
        cleaned = v.strip()[:48]
        if not cleaned:
            raise ValueError("Nama folder tidak boleh kosong.")
        return cleaned

    @field_validator("color")
    @classmethod
    def clean_folder_color(cls, v: str) -> str:
        allowed = {"#2DD4BF", "#38BDF8", "#F59E0B", "#FB7185", "#A3E635", "#FB923C"}
        upper = (v or "#2DD4BF").strip().upper()
        return upper if upper in allowed else "#2DD4BF"


class FolderUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    color: str | None = None
    is_collapsed: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_opt_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()[:48]
        if not cleaned:
            raise ValueError("Nama folder tidak boleh kosong.")
        return cleaned

    @field_validator("color")
    @classmethod
    def clean_opt_color(cls, v: str | None) -> str | None:
        if v is None:
            return None
        allowed = {"#2DD4BF", "#38BDF8", "#F59E0B", "#FB7185", "#A3E635", "#FB923C"}
        upper = v.strip().upper()
        return upper if upper in allowed else "#2DD4BF"


class ScenarioFolderAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder_id: str | None = None
# ---------------------------------------------------------------------------
# 7. Kontrak Aksi Channel (Rename, Clone, Inspect Config) & Kustomisasi Makro
# ---------------------------------------------------------------------------

class ScenarioUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    segment: SegmentType | None = None
    premise: str | None = None
    world_rules: str | None = None

    @field_validator("title")
    @classmethod
    def clean_opt_title(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()[:120]
        if not cleaned:
            raise ValueError("Judul percakapan tidak boleh kosong.")
        return cleaned

    @field_validator("premise")
    @classmethod
    def clean_opt_premise(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()[:1500]
        if not cleaned:
            raise ValueError("Premis tidak boleh kosong.")
        return cleaned

    @field_validator("world_rules")
    @classmethod
    def clean_opt_rules(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip()[:1200]


class ScenarioCloneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    folder_id: str | None = None

    @field_validator("title")
    @classmethod
    def clean_clone_title(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()[:120]
        return cleaned or None


class ScenarioConfigDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    title: str
    segment: SegmentType
    premise: str
    world_rules: str
    rng_seed: int
    folder_id: str | None = None
    branches_count: int = 0
    nodes_count: int = 0
    actors_count: int = 0
    anchors_count: int = 0
    created_at: str


class BranchRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str

    @field_validator("name")
    @classmethod
    def clean_br_name(cls, v: str) -> str:
        cleaned = v.strip()[:48]
        if not cleaned:
            raise ValueError("Nama cabang tidak boleh kosong.")
        return cleaned


class MacroDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    macro_id: str
    action_key: str
    label: str
    shortcut: str
    category: Literal["system", "custom"] = "system"
    command_text: str = ""
    is_enabled: bool = True
    updated_at: str


class MacroUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    macro_id: str | None = None
    action_key: str = "custom_command"
    label: str
    shortcut: str
    category: Literal["system", "custom"] = "custom"
    command_text: str = ""
    is_enabled: bool = True

    @field_validator("label")
    @classmethod
    def clean_m_label(cls, v: str) -> str:
        cleaned = v.strip()[:64]
        if not cleaned:
            raise ValueError("Nama makro tidak boleh kosong.")
        return cleaned

    @field_validator("shortcut")
    @classmethod
    def clean_m_shortcut(cls, v: str) -> str:
        cleaned = v.strip()[:40]
        if not cleaned:
            raise ValueError("Kombinasi tombol pintasan tidak boleh kosong.")
        return cleaned

    @field_validator("command_text")
    @classmethod
    def clean_m_cmd(cls, v: str) -> str:
        return (v or "").strip()[:300]
# ---------------------------------------------------------------------------
# 8. Kontrak AI Worldbuilder Draft & Saluran OOC {str} (v1.5 id)
# ---------------------------------------------------------------------------

class BlueprintGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    segment: SegmentType | None = None
    play_mode: PlayMode = "prose"
    language: StoryLanguage = "id"
    llm_config: LLMConfig = Field(default_factory=LLMConfig)

    @field_validator("prompt")
    @classmethod
    def validate_prompt_nonempty(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("Premis atau draf awal tidak boleh kosong.")
        return cleaned[:3000]


class BlueprintDraftResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft: ScenarioCreateRequest
    generated_by_llm: bool = False
    model_used: str = ""
    notes: str = ""


class OOCQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    branch_id: str
    head_node_id: str
    ooc_text: str
    llm_config: LLMConfig = Field(default_factory=LLMConfig)
    session_state: dict[str, object] = Field(default_factory=dict)

    @field_validator("ooc_text")
    @classmethod
    def validate_ooc_nonempty(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("Pesan OOC tidak boleh kosong.")
        return cleaned[:1500]


class OOCQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply_markdown: str
    action_taken: str | None = None
    updated_session_config: dict[str, object] | None = None
    graph_changed: bool = False
    graph: GraphPayload | None = None
