-- Inisialisasi Skema Inti Whenyhh.ai (SQLite 3.37+ STRICT Tables + WAL)

CREATE TABLE IF NOT EXISTS scenarios (
    scenario_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    segment TEXT NOT NULL CHECK(segment IN ('umum', 'kebijakan', 'kreator')),
    premise TEXT NOT NULL,
    world_rules TEXT NOT NULL,
    rng_seed INTEGER NOT NULL DEFAULT 42,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS actor_cores (
    actor_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    core_identity TEXT NOT NULL,
    voice_anchor TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS branches (
    branch_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    head_node_id TEXT,
    parent_branch_id TEXT,
    forked_from_node_id TEXT,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS nodes (
    node_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(branch_id) ON DELETE CASCADE,
    parent_id TEXT REFERENCES nodes(node_id),
    turn_index INTEGER NOT NULL CHECK(turn_index >= 0),
    user_action TEXT NOT NULL,
    narrative_text TEXT NOT NULL,
    arc_summary TEXT NOT NULL DEFAULT '',
    ticking_clocks_json TEXT NOT NULL DEFAULT '{}',
    sim_pulse_seed TEXT NOT NULL DEFAULT '',
    raw_delta_json TEXT NOT NULL DEFAULT '{}',
    prompt_tokens INTEGER NOT NULL DEFAULT 0 CHECK(prompt_tokens >= 0),
    completion_tokens INTEGER NOT NULL DEFAULT 0 CHECK(completion_tokens >= 0),
    latency_ms INTEGER NOT NULL DEFAULT 0 CHECK(latency_ms >= 0),
    is_fallback INTEGER NOT NULL DEFAULT 0 CHECK(is_fallback IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS actor_states (
    node_id TEXT NOT NULL REFERENCES nodes(node_id) ON DELETE CASCADE,
    actor_id TEXT NOT NULL REFERENCES actor_cores(actor_id) ON DELETE CASCADE,
    location TEXT NOT NULL,
    mood INTEGER NOT NULL CHECK(mood BETWEEN 1 AND 3),
    needs_json TEXT NOT NULL,
    short_goal TEXT NOT NULL,
    PRIMARY KEY (node_id, actor_id)
) STRICT;

CREATE TABLE IF NOT EXISTS relation_edges (
    node_id TEXT NOT NULL REFERENCES nodes(node_id) ON DELETE CASCADE,
    source_actor_id TEXT NOT NULL REFERENCES actor_cores(actor_id) ON DELETE CASCADE,
    target_actor_id TEXT NOT NULL REFERENCES actor_cores(actor_id) ON DELETE CASCADE,
    trust INTEGER NOT NULL CHECK(trust BETWEEN -5 AND 5),
    affinity INTEGER NOT NULL CHECK(affinity BETWEEN -5 AND 5),
    tension INTEGER NOT NULL CHECK(tension BETWEEN 0 AND 5),
    relation_tag TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (node_id, source_actor_id, target_actor_id)
) STRICT;

CREATE TABLE IF NOT EXISTS causal_anchors (
    anchor_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
    origin_node_id TEXT NOT NULL REFERENCES nodes(node_id) ON DELETE CASCADE,
    anchor_text TEXT NOT NULL,
    severity INTEGER NOT NULL CHECK(severity BETWEEN 1 AND 3),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1))
) STRICT;

CREATE INDEX IF NOT EXISTS idx_nodes_parent ON nodes(parent_id);
CREATE INDEX IF NOT EXISTS idx_nodes_branch_turn ON nodes(branch_id, turn_index);
CREATE INDEX IF NOT EXISTS idx_anchors_origin ON causal_anchors(origin_node_id, is_active);

CREATE TABLE IF NOT EXISTS conversation_folders (
    folder_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#2DD4BF',
    is_collapsed INTEGER NOT NULL DEFAULT 0 CHECK(is_collapsed IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS scenario_folders (
    scenario_id TEXT PRIMARY KEY REFERENCES scenarios(scenario_id) ON DELETE CASCADE,
    folder_id TEXT NOT NULL REFERENCES conversation_folders(folder_id) ON DELETE CASCADE
) STRICT;

CREATE INDEX IF NOT EXISTS idx_scenario_folders_folder ON scenario_folders(folder_id);

CREATE TABLE IF NOT EXISTS user_macros (
    macro_id TEXT PRIMARY KEY,
    action_key TEXT NOT NULL,
    label TEXT NOT NULL,
    shortcut TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'system',
    command_text TEXT NOT NULL DEFAULT '',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK(is_enabled IN (0, 1)),
    updated_at TEXT NOT NULL
) STRICT;
