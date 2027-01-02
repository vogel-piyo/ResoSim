//! 書き出した JSON からキャラクター（`Character`）を組む。Rust が振る舞いを知らないクラスがあれば
//! `Unsupported` を返す（呼び出し側は Python で回す）。

use super::crimson::{SkillConsts, TAG_COMBO, TAG_SWING, TAG_WRATH};
use super::imagine::{parse_target, ImagineKind};
use super::GoblinBuffInfo;
use super::misc::{SpecialConsts, TsConsts};
use super::*;
use crate::data::*;
use crate::fields::WorkingStat;
use serde_json::Value;
use std::collections::{HashMap, HashSet};

/// 振る舞いのクラスごとに、上書きしているはずのフック（Python の `overrides`）。違えば読まない
fn expected_hooks(behaviour: &str) -> Option<&'static [&'static str]> {
    Some(match behaviour {
        "CrimsonGaugeConversion" => &["modify_raw", "modify_final", "on_hit"],
        "TwinStrikerCrimsonPassive" => &["modify_raw", "modify_final", "modify_settled", "on_hit", "on_cast", "on_resource_gain", "adjust_target_bonuses"],
        "StatNodeAbility" | "Module" | "ModuleLinkBonus" | "RefinementNode" | "KiwamiAdaptability" => &["modify_raw"],
        "BurningCharge" | "FlameDanceUltimate" | "Starfire" => &["on_hit"],
        "FallingFlameDanceFirst" | "EndingFlame" => &["on_cast"],
        "DreamArrowRainCore" => &["on_cast", "psychoscope_ready_time"],
        "RagingFlameEdge2" | "FlameArmorBreak" | "CrimsonImpactCombo" | "FlameAreaHaste" | "FlameBreakingSlash"
        | "FallingFlameDanceSecond" | "BurnAttack" | "FlameAcceleration" | "FlameFocus" | "MultiFlameSlash"
        | "RefinementFlourish" | "SixthSenseX6"
        | "SingularityX1" | "SingularityX4" => &["modify_final"],
        "SixthSenseX1" => &["modify_final", "modify_settled"],
        "SingularityX2" | "SingularityX3" => &["modify_settled"],
        "RagingFlameEdge1" => &["on_resource_spend"],
        "SixthSenseX4" => &["modify_final", "eruption_stage_bonus"],
        "SoulFlame" | "FlameCrit" | "LinkBonds" => &["modify_raw"],
        "FlameSecretArt" => &["on_hit", "on_resource_gain"],
        "CrossRush" => &["on_hit", "on_battle_start"],
        "FlameChain" => &["modify_final", "on_hit", "on_cast"],
        "EruptionFlameDance" => &["modify_final", "on_hit"],
        "InfernoMastery" => &["modify_raw", "on_cast"],
        "CrimsonResolve" | "FallenFlameFate" | "SixthSenseX7" => &["modify_final", "on_cast"],
        "SixthSenseX8" => &["on_cast"],
        "FlameContract" | "FlameAreaSpiritFire" | "DamageTypeBoost" | "SpecialDamageBoost" | "EliteStrike"
        | "Imprint" => &["modify_raw", "modify_final"],
        "FlameFlash" => &["on_hit", "on_cast"],
        "SpiritFireHarvest" => &["on_kill"],
        "KiwamiDamageAmp" => &["modify_raw", "on_hit", "adjust_target_bonuses"],
        "KiwamiHpWave" => &["modify_raw", "modify_final", "on_cast", "on_hit", "on_resource_gain", "on_resource_spend"],
        "EliteFood" => &["modify_raw", "modify_final"],
        "BattleWillCore" => &["on_battle_start", "on_hit"],
        "IllusionCollapseCore" => &["on_hit", "psychoscope_ready_time"],
        "ImagineManifestCore" => &["modify_final", "on_hit", "on_cast"],
        "Inspiration" | "MeritMarksCore" => &["modify_raw", "modify_final"],
        "StackingBurstCore" => &["on_hit", "modify_raw", "modify_final"],
        "ElementSymphonyCore" => &["on_cast", "on_hit", "modify_raw", "modify_final"],
        "Weaken" => &["modify_final"],
        "WillShock" | "IllusionImpact" => &["modify_settled"],
        "TenfoldRoar" => &[],
        "GenmuTwoPiece" | "GenmuFourPiece" | "KyoshokuTwoPiece" | "KyoshokuFourPiece" | "S4CrimsonTwoPiece"
        | "FinalRateBonus" | "AmpBonus" | "SkillTypeAmpBonus" | "ChannelAmpBonus" | "BuffActiveAmpBonus"
        | "LuckyAmpBonus" => &["modify_final"],
        "RawRateBonus" | "InfiniteThought" | "AllyKiwamiLuckCrit" => &["modify_raw"],
        "VerdantOracle" | "VowRite" => &["modify_raw", "modify_final"],
        "UnityPower" => &["modify_final"],
        "InfiniteThoughtLateChant" | "BeatPerformerResonance" => &["modify_raw", "on_battle_start"],
        "BeatPerformerFinale" | "AllyImagine" => &["on_battle_start"],
        // スキル
        "BlazingSwing" => &["attacks_for", "cancelable_by", "activation_length", "can_use", "on_use", "on_finish", "on_cancel"],
        "BlazeAxe" => &["on_hit"],
        "VortexImpact" => &["on_use"],
        "BurningGear" => &["on_finish"],
        "BurningRush" => &["can_use", "on_use", "on_channel_tick", "on_cancel", "on_channel_end"],
        "BurningCross" => &["on_hit", "costs_for", "on_use"],
        "TwinRush" => &["on_finish"],
        "Ignition" => &["on_use", "on_finish"],
        "LavaImpact" => &["on_hit", "can_use", "on_finish"],
        "CrimsonImpact" => &["on_hit", "attacks_for", "on_finish"],
        "FinalStrike" => &["modify_final"],
        "DreamArrowS4" => &["modify_settled"],
        "Eruption" => &[],
        "FlameSpin" => &["modify_final", "attacks_for"],
        "FlameArea" => &["hit_is_live"],
        "WrathAxe" => &["on_use", "on_finish"],
        "WrathAxeStage" => &["attacks_for", "can_use", "on_use", "on_finish"],
        "AxeSpiral" => &["cancelable_by", "can_use", "on_use", "on_finish", "on_channel_tick", "on_cancel", "on_channel_end"],
        "Imagine" | "ElementBonusImagine" | "Denvel" | "GoblinKing" | "Dogolman" | "GoblinGuard"
        | "EclipseBloomShade" | "PhantomBloomWreck" => &["modify_raw", "modify_final", "on_use"],
        "Predator" => &["modify_raw", "modify_final", "modify_settled", "on_hit", "on_use"],
        "MukuScout" | "Igoleus" | "BloodBowl" | "Olvera" | "Lolora" | "Farfalla" | "RagingGold"
        | "ForeignBanditChief" | "StormGoblinKing" | "GoblinWarlord" | "KillerCrabSpider" | "GoblinArcher"
        | "MukuWarrior" | "GilmyHunter" | "TrickElder" | "EvilHealer" | "KokuraiCommander" | "MoonAndHaze" | "StreamShadow"
            => &["modify_raw", "modify_final", "on_hit", "on_use"],
        "GensaiNappo" => &["modify_raw", "modify_final", "on_cast", "attacks_for", "on_use"],
        "FrenziedOverlord" | "Boyce" | "DeepGreenFang" | "DarkMistSwordsmanCaptain" | "DarkRiverFin"
            => &["modify_raw", "modify_final", "on_cast", "on_use"],
        "ThunderOgre" | "ValleyVanguard" => &["modify_raw", "modify_final", "on_battle_start", "on_use"],
        "KingGilmy" | "FlameHorn" | "Tonatiuh" => &["modify_raw", "modify_final", "on_hit", "on_cast", "on_use"],
        "VoidOgre" => &["modify_raw", "modify_final", "on_hit", "on_use", "on_finish"],
        "CabbageCruel" => &["modify_raw", "modify_final", "on_hit", "attacks_for", "on_use"],
        "KokuraiVanguardCaptain" => &["modify_raw", "modify_final", "on_cast", "attacks_for", "on_use"],
        "ValleyHunter" => &["modify_raw", "modify_final", "on_cast", "can_use", "on_use"],
        "ImagineProc" | "TonatiuhEcho" | "StreamShadowBurst" => &[],
        "MoonCurse" => &["modify_settled"],
        // 双炎型（`formless.rs`）
        "FormlessRank" => &["modify_raw", "modify_final", "on_hit", "on_cast"],
        "TwinStrikerFormlessPassive" => &["modify_raw", "modify_final", "modify_settled", "on_hit", "on_cast", "on_resource_gain", "adjust_target_bonuses"],
        "FormlessRankBuff" | "CrimsonBlowDerive.Blaze" | "FormlessEndingFlame.Buff" | "FormlessCombo.Stack"
        | "FormlessGenmuTwoPiece.Stack" | "FormlessGenmuFourPiece.Buff" => &["modify_active_final"],
        "FormlessStarfire.Stack" | "S4FormlessTwoPiece.Buff" => &["modify_active_raw"],
        "FlameAxePact" => &["modify_final", "on_cast"],
        "FlameWheelReturn" => &["on_formless_rank_gain"],
        "SpiritFireReturn" | "HellfireMeteor" | "FormlessEndingFlame" | "S4FormlessTwoPiece" => &["on_cast"],
        "CrimsonBlowDerive" => &["on_cast", "on_formless_rank_gain", "on_burning_gear_finish"],
        "EruptionBreakLuck" | "JakumetsuHellfire" | "SupremeBattlefield" | "LuckyBlade" | "EruptionFlame"
        | "EruptionCombo" | "EruptionLucky" | "FormlessKyoshokuTwoPiece" => &["modify_final"],
        "EruptionLuck" => &["modify_final", "eruption_luck_bonus"],
        "FormlessLuckySoul" => &["modify_final"],
        "FormlessStrengthSoul" | "FormlessKyoshokuFourPiece" => &["modify_raw"],
        "FlameAssault" | "Inferno" | "FormlessCombo" | "FormlessStarfire" | "FormlessGenmuTwoPiece" | "FormlessGenmuFourPiece" => &["on_hit"],
        "DoubleInferno" => &["on_hit"],
        "SixthSenseX3" => &["on_hit"],
        "FlareBurstInferno" => &["on_oni_bi_applied"],
        "BurnAcceleration" | "S4FormlessFourPiece" => &["on_cast", "on_formless_rank_gain"],
        "SpiralBlow" => &["on_finish"],
        "CrimsonBlow" | "CrimsonBlowStage2" | "EnergyReflux" => &["on_finish"],
        "OniBi" => &[],
        "FlareBurst" => &["modify_final", "on_finish", "adjust_target_bonuses"],
        "HellfireMeteorStrike" => &["modify_final"],
        _ => return None,
    })
}

/// 双炎型のアビリティのうち、炎舞のアビリティと短い名前が同じもの
fn formless_behaviour(full: &str, behaviour: &str) -> String {
    if full.contains("twin_striker_formless") {
        for name in ["Starfire", "EndingFlame"] {
            if behaviour == name || behaviour.starts_with(&format!("{name}.")) { return format!("Formless{behaviour}"); }
        }
    }
    behaviour.to_string()
}

/// ビットを持たないフックのうち、それだけでも振る舞いが要るもの
const FORMLESS_ONLY_HOOKS: &[&str] = &["on_formless_rank_gain", "on_burning_gear_finish", "on_oni_bi_applied", "eruption_luck_bonus"];

fn check_hooks(info: &ClassInfo) -> Res<String> {
    let behaviour = formless_behaviour(&info.behaviour, short(&info.behaviour));
    let Some(expected) = expected_hooks(&behaviour) else {
        return unsupported(format!("未対応のクラス: {} ({})", info.name, info.behaviour));
    };
    let mine: HashSet<&str> = info.hooks.iter().map(|s| s.as_str()).collect();
    let want: HashSet<&str> = expected.iter().copied().collect();
    if mine != want {
        return unsupported(format!("フックが違う: {} {:?} != {:?}", info.name, info.hooks, expected));
    }
    Ok(behaviour)
}

const IMAGINE_BEHAVIOURS: &[&str] = &[
    "Imagine", "ElementBonusImagine", "Denvel", "GoblinKing", "Dogolman", "GoblinGuard", "EclipseBloomShade",
    "PhantomBloomWreck", "MukuScout", "Igoleus", "Predator", "BloodBowl", "Olvera", "Lolora", "Farfalla", "RagingGold",
    "ForeignBanditChief", "StormGoblinKing", "GoblinWarlord", "KillerCrabSpider", "GoblinArcher", "MukuWarrior",
    "GilmyHunter", "TrickElder", "EvilHealer", "KokuraiCommander", "MoonAndHaze", "StreamShadow", "GensaiNappo", "FrenziedOverlord",
    "Boyce", "DeepGreenFang", "DarkMistSwordsmanCaptain", "DarkRiverFin", "ThunderOgre", "ValleyVanguard", "KingGilmy",
    "FlameHorn", "Tonatiuh", "VoidOgre", "CabbageCruel", "KokuraiVanguardCaptain", "ValleyHunter",
];

fn op_of(text: &str) -> Res<Op> {
    Ok(match text { "<" => Op::Lt, "<=" => Op::Le, ">" => Op::Gt, ">=" => Op::Ge, _ => return unsupported(format!("比較: {text}")) })
}

fn skill_data(props: &Props, names: &mut Names, resources: &[String]) -> Res<SkillData> {
    let name = match props.s("name") { Some(n) => names.intern(n), None => NO_NAME };
    let costs = props.list("costs").iter().map(|c| {
        let r = c["resource"].as_str().unwrap();
        let i = resources.iter().position(|x| x == r).unwrap_or_else(|| panic!("リソース: {r}"));
        (i, vnum(&c["amount"]))
    }).collect();
    let falloff = match props.get("single_target_falloff") {
        Some(Value::Object(m)) => {
            let last = m.keys().map(|k| k.parse::<usize>().unwrap()).max().unwrap_or(0);
            let mut table = vec![(0usize, 0.0f64); last + 1];
            for (k, v) in m { let k: usize = k.parse().unwrap(); table[k] = (vnum(&v[0]) as usize, vnum(&v[1])); }
            Some(table)
        }
        _ => None,
    };
    Ok(SkillData {
        name,
        stype: SkillType::parse(props.s("skill_type")),
        chant: props.s("execution") == Some("chant"),
        cast_time: props.fd("cast_time", 0.0),
        chant_time: props.fd("chant_time", 0.0),
        fixed_cast_time: props.b("fixed_cast_time"),
        recast: props.fd("recast", 0.0),
        charge_time: props.fd("charge_time", 0.0),
        max_charges: props.fd("max_charges", 1.0) as i32,
        use_delay: props.fd("use_delay", 0.0),
        hit_delay: props.fd("hit_delay", 0.0),
        channel: props.b("channel"),
        channel_interval: props.fd("channel_interval", 0.0),
        channel_duration: props.fo("channel_duration"),
        channel_first_delay: props.fd("channel_first_delay", 0.0),
        channel_uses_attack_speed: props.b("channel_uses_attack_speed"),
        self_use_block: props.s("self_use") == Some("block"),
        attacks: read_attacks(props.list("attacks"), TAG_ATTACKS),
        channel_attacks: read_attacks(props.list("channel_attacks"), TAG_CHANNEL),
        costs,
        can_be_lucky: !matches!(props.get("can_be_lucky"), Some(Value::Bool(false))),
        tag: match props.s("target_tag") { Some("area") => Tag::Area, Some("full") => Tag::Full, _ => Tag::Single },
        max_targets: props.fo("max_targets").map(|x| x as usize),
        separate_target_hits: props.b("separate_target_hits"),
        used_as_mastery: props.b("used_as_mastery"),
        by_summon: props.b("by_summon"),
        falloff,
        always_crit: props.b("always_crit"),
        can_crit: !matches!(props.get("can_crit"), Some(Value::Bool(false))),
        element: props.s("element").map(Elem::parse),
        scaling: match props.s("scaling") {
            Some("defense") => Scaling::Defense, Some("hp") => Scaling::Hp,
            Some("season_strength") => Scaling::SeasonStrength, _ => Scaling::Atk,
        },
        luck_effect: props.b("luck_effect"),
        is_melee: props.b("is_melee"),
    })
}

fn table(list: &[Value]) -> Res<Vec<(StatTarget, f64)>> {
    let mut out = Vec::new();
    for row in list {
        let target = row[0].as_str().unwrap();
        let Some(t) = parse_target(target) else { return unsupported(format!("イマジンの行き先: {target}")) };
        out.push((t, vnum(&row[1])));
    }
    Ok(out)
}

struct Loader<'j> {
    v: &'j Value,
    classes: Classes,
    names: Names,
    resource_names: Vec<String>,
}

impl<'j> Loader<'j> {
    fn skill_beh(&mut self, behaviour: &str, info: &ClassInfo) -> Res<SBeh> {
        let p = &info.props;
        Ok(match behaviour {
            "BlazingSwing" => SBeh::BlazingSwing,
            "BlazeAxe" => SBeh::BlazeAxe,
            "VortexImpact" => SBeh::VortexImpact,
            "BurningRush" => SBeh::BurningRush,
            "LavaImpact" => SBeh::LavaImpact,
            "BurningCross" => SBeh::BurningCross,
            "Ignition" => SBeh::Ignition,
            "CrimsonImpact" => SBeh::CrimsonImpact,
            "FinalStrike" => SBeh::FinalStrike { crits: p.fd("crits", 0.0) },
            "Eruption" => SBeh::Eruption,
            "FlameSpin" => SBeh::FlameSpin { genmou: p.fd("genmou_bonus", 0.0) },
            "FlameArea" => SBeh::FlameArea,
            "TwinRush" => SBeh::TwinRush,
            "WrathAxe" => SBeh::WrathAxe { stage: 0, follow: false },
            "WrathAxeStage" => SBeh::WrathAxe { stage: p.f("STAGE") as usize, follow: true },
            "AxeSpiral" => SBeh::AxeSpiral,
            "BurningGear" => SBeh::BurningGear,
            "DreamArrowS4" => SBeh::DreamArrow,
            "WillShock" => SBeh::WillShock,
            "TenfoldRoar" => SBeh::TenfoldRoar,
            "IllusionImpact" => SBeh::IllusionImpact,
            "ImagineProc" => SBeh::ImagineProc { source: NO_NAME },
            "MoonCurse" => SBeh::MoonCurse { source: NO_NAME },
            "TonatiuhEcho" | "StreamShadowBurst" => SBeh::Plain,
            "SpiralBlow" => SBeh::SpiralBlow,
            "CrimsonBlow" | "CrimsonBlowStage2" => SBeh::CrimsonBlow,
            "EnergyReflux" => SBeh::EnergyReflux,
            "OniBi" => SBeh::OniBi,
            "FlareBurst" => SBeh::FlareBurst { damage_up: 0.0 },
            "HellfireMeteorStrike" => SBeh::HellfireMeteorStrike { genmou: 0.0 },
            b if IMAGINE_BEHAVIOURS.contains(&b) => self.imagine_beh(b, info)?,
            _ => return unsupported(format!("未対応のスキル: {behaviour}")),
        })
    }

    fn imagine_beh(&mut self, behaviour: &str, info: &ClassInfo) -> Res<SBeh> {
        let p = &info.props;
        let refine = p.fd("refine", 5.0) as usize;
        let val = |key: &str| -> f64 {
            match p.get(key) {
                Some(Value::Array(a)) => vnum(&a[refine]),
                Some(v) => vnum(v),
                None => panic!("イマジンの属性が無い: {key}"),
            }
        };
        let buff = p.class("Buff").ok_or_else(|| Unsupported("Buff".into()))?.to_string();
        let buff_cls = self.classes.intern(&buff);
        let buff_info = self.classes.info.get(&buff_cls).cloned().ok_or_else(|| Unsupported(format!("Buff のクラス: {buff}")))?;
        let buff_beh = short(&buff_info.behaviour).to_string();
        if !["ImagineBuff", "_StackingBuff", "Lolora.Buff", "RagingGold.Buff", "EclipseBloomShade.Buff"].contains(&buff_beh.as_str()) {
            return unsupported(format!("イマジンのバフ: {buff_beh}"));
        }
        let buff_hooks = hook_bits(&buff_info.hooks);
        let intern = |names: &mut Names, suffix: &str| names.intern(&format!("{}_{}", p.s("name").unwrap(), suffix));
        for suffix in ["burst", "defense_strike", "lightning", "burn", "meteor", "tide", "guard", "archer", "forest_warrior",
                       "storm_warrior", "storm_king", "explosion", "erosion", "arrow", "strike", "thunder", "extra", "curse",
                       "pulse"] {
            intern(&mut self.names, suffix);
        }
        let attack_of = |h: &Value| -> Attack {
            let ratio = match &h["ratio"] { Value::Array(a) => vnum(&a[refine]), v => vnum(v) };
            Attack { ratio, fixed: vnum(&h["fixed"]), delay: num(&h["delay"]).unwrap_or(0.0), at: num(&h["at"]),
                     max_targets: num(&h["max_targets"]).map(|x| x as usize), tag: 0 }
        };
        let elem = |e: &str| Some(Elem::parse(e));
        let kind = match behaviour {
            "Imagine" | "ElementBonusImagine" | "Dogolman" => ImagineKind::Generic,
            "MukuScout" => ImagineKind::MukuScout {
                stacks: p.f("STACKS"), hits_per_stack: p.f("HITS_PER_STACK"), window: p.f("WINDOW"),
                stack_duration: p.f("STACK_DURATION"), atk_per_stack: p.f("ATK_PER_STACK"),
            },
            "Denvel" => ImagineKind::Denvel { dmg: val("DMG"), per_hp: val("PER_HP"), cap: val("CAP"), hp_step: val("HP_STEP"),
                                              interval: val("DRAIN_INTERVAL"), rate: val("DRAIN_RATE") },
            "Igoleus" => ImagineKind::Igoleus { threshold: val("CRIT_THRESHOLD"), conversion: val("CONVERSION"),
                                                cap: val("CONVERSION_CAP"), stack: val("STACK"), max: val("MAX_STACKS"),
                                                duration: val("STACK_DURATION") },
            "GensaiNappo" => {
                let forms_v = p.get("FORMS").and_then(|f| f.as_object()).ok_or_else(|| Unsupported("FORMS".into()))?;
                let mut forms = Vec::new();
                for key in ["storm", "divine", "gale", "beat"] {
                    let f = &forms_v[key];
                    forms.push((attack_of(&f[0]), vnum(&f[1])));
                }
                ImagineKind::GensaiNappo { forms, gale_dmg: val("GALE_DMG"), gale_duration: val("GALE_DURATION"),
                                           beat: val("BEAT_REDUCTION"), passive: val("PASSIVE_REDUCTION") }
            }
            "Predator" => ImagineKind::Predator { atk: val("ATK"), max: val("MAX_STACKS"), duration: val("STACK_DURATION"),
                                                  per_mastery: val("ACTIVE_PER_MASTERY"), cap: val("ACTIVE_CAP") },
            "FrenziedOverlord" => ImagineKind::FrenziedOverlord { per: val("PER_STACK"), max: val("MAX_STACKS"), lock: val("LOCK") },
            "BloodBowl" => ImagineKind::BloodBowl { extra: val("EXTRA"), burst: val("BURST"), every: val("EVERY") },
            "Olvera" => ImagineKind::Olvera { chance: val("SEED_CHANCE"), duration: val("SEED_DURATION"), burst: val("BURST"),
                                              icd: val("BURST_ICD") },
            "Lolora" => {
                let base = p.class("BaseBuff").ok_or_else(|| Unsupported("BaseBuff".into()))?.to_string();
                let offsets = p.list("HIT_OFFSETS");
                ImagineKind::Lolora { dmg: val("DMG"), per: val("PER_STACK"), hits: val("HITS_PER_STACK"), max: val("MAX_STACKS"),
                                      max_ext: val("MAX_EXTENSIONS"), ext: val("EXTENSION"), drain: val("DRAIN"),
                                      last_hit: val("FIRST_HIT") + vnum(offsets.last().unwrap()),
                                      n_hits: p.list("HITS").len() as f64, base_cls: self.classes.intern(&base) }
            }
            "Boyce" => ImagineKind::Boyce { atk: val("ATK"), per: val("PER_STACK"), attack_speed: val("ATTACK_SPEED"),
                                            chant_speed: val("CHANT_SPEED"), max: val("MAX_STACKS"), max_ext: val("MAX_EXTENSIONS"),
                                            ext: val("EXTENSION") },
            "Farfalla" => ImagineKind::DefenseStrike { ratio: val("RATIO") + 0.0 * val("PER_LEVEL"), needs_active: true },
            "KokuraiCommander" => ImagineKind::DefenseStrike { ratio: val("RATIO") + 0.0 * val("PER_LEVEL"), needs_active: true },
            "RagingGold" => ImagineKind::RagingGold { lightning: val("LIGHTNING") },
            "ForeignBanditChief" => ImagineKind::ForeignBanditChief { burn: val("BURN"), duration: val("BURN_DURATION"),
                                                                      interval: val("BURN_INTERVAL"), icd: val("LUCK_ICD") },
            "StormGoblinKing" => {
                if !p.list("plains").is_empty() { return unsupported("plains"); }
                ImagineKind::StormGoblinKing { luck_effect: val("LUCK_EFFECT"), meteor: val("METEOR"), icd: val("LUCK_ICD"),
                                               g5: val("G5_REDUCTION") }
            }
            "ThunderOgre" => ImagineKind::ThunderOgre { lightning: val("LIGHTNING"), interval: val("INTERVAL"), reduction: val("REDUCTION") },
            "KingGilmy" => ImagineKind::KingGilmy { chance: val("CHANCE"), reduction: val("REDUCTION"), icd: val("ICD"), extra: val("EXTRA") },
            "GoblinKing" => {
                let g = p.get("GOBLINS").and_then(|g| g.as_object()).ok_or_else(|| Unsupported("GOBLINS".into()))?;
                let mut goblins = Vec::new();
                for key in ["guard", "archer", "forest_warrior", "storm_warrior", "storm_king"] {
                    let row = &g[key];
                    let ratio = match &row[0] { Value::Array(a) => vnum(&a[refine]), v => vnum(v) };
                    let cls_name = row[2]["$class"].as_str().unwrap().to_string();
                    let cls = self.classes.intern(&cls_name);
                    goblins.push((ratio, vnum(&row[1]), cls, vnum(&row[3])));
                }
                ImagineKind::GoblinKing { forest: val("FOREST_CHANCE"), storm: val("STORM_CHANCE"), king_share: val("STORM_KING_SHARE"), goblins }
            }
            "GoblinWarlord" => ImagineKind::GoblinWarlord { reduction: val("REDUCTION") },
            "FlameHorn" => ImagineKind::FlameHorn { luck: val("LUCK"), luck_damage: val("LUCK_DAMAGE"), explosion: val("EXPLOSION"),
                                                    uses: val("USES"), cooldown: val("COOLDOWN"), active_cooldown: val("ACTIVE_COOLDOWN") },
            "KillerCrabSpider" => ImagineKind::KillerCrabSpider { explosion: val("EXPLOSION"), stack: val("STACK"), max: val("MAX_STACKS"),
                                                                  duration: val("STACK_DURATION"), icd: val("LUCK_ICD") },
            "DeepGreenFang" => ImagineKind::DeepGreenFang { reduction: val("ULT_REDUCTION") },
            "VoidOgre" => ImagineKind::VoidOgre { erosion: val("EROSION"), fixed: val("EROSION_FIXED"), stacks: val("STACKS"),
                                                  ticks: val("TICKS"), erosion_name: intern(&mut self.names, "erosion") },
            "GoblinGuard" => ImagineKind::GoblinGuard { defense_down: val("DEFENSE_DOWN") },
            "GoblinArcher" => ImagineKind::LuckProc { ratio: val("ARROW"), icd: val("LUCK_ICD"), suffix: "arrow", element: elem("none") },
            "GilmyHunter" => ImagineKind::LuckProc { ratio: val("THUNDER"), icd: val("LUCK_ICD"), suffix: "thunder", element: elem("thunder") },
            "TrickElder" => ImagineKind::LuckProc { ratio: val("EXPLOSION"), icd: val("LUCK_ICD"), suffix: "explosion", element: elem("light") },
            "MukuWarrior" => ImagineKind::MukuWarrior { strike: val("STRIKE"), icd: val("ICD") },
            "DarkMistSwordsmanCaptain" => ImagineKind::DarkMistSwordsman { max: val("MAX_STACKS"), per: val("PER_STACK") },
            "EvilHealer" => ImagineKind::EvilHealer { extra: val("EXTRA"), interval: val("INTERVAL") },
            "CabbageCruel" => ImagineKind::CabbageCruel { explosion: val("EXPLOSION"), icd: val("LUCK_ICD") },
            "KokuraiVanguardCaptain" => ImagineKind::KokuraiVanguard { reduction: val("REDUCTION"), max: val("MAX_STACKS"), penalty: val("PENALTY") },
            "EclipseBloomShade" | "PhantomBloomWreck" => {
                let w = |k: &str| crate::fields::WorkingStat::field_index(p.s(k).unwrap()).unwrap();
                let f = crate::fields::FinalStat::field_index(p.s("RATE_FIELD").unwrap()).unwrap();
                let eclipse = behaviour == "EclipseBloomShade";
                ImagineKind::ScalingRemnant {
                    raw: w("RAW_FIELD"), rate_field: f, bonus: w("BONUS_FIELD"), per_10k: val("PASSIVE_PER_10K"),
                    cap: val("PASSIVE_CAP"), per_step: val("ELEMENT_ATK_PER_STEP"), step: val("RATE_STEP"), threshold: val("THRESHOLD"),
                    class_dmg: if eclipse { val("CLASS_DMG") } else { 0.0 }, recast: if eclipse { 0.0 } else { val("RECAST_SPEED") },
                }
            }
            "MoonAndHaze" => ImagineKind::MoonAndHaze { curse: val("CURSE"), icd: val("ICD"), curse_cls: self.class_id("MoonCurse"),
                                                        luck_crit: val("LUCK_CRIT"), drop: val("LUCK_CRIT_DROP"),
                                                        per_drop: val("HITS_PER_DROP"), max_drops: val("MAX_DROPS") },
            "StreamShadow" => ImagineKind::StreamShadow { ratio: val("RATIO"), interval: val("INTERVAL"), burst_cls: self.class_id("StreamShadowBurst") },
            "Tonatiuh" => ImagineKind::Tonatiuh { echo: val("ECHO"), crit_damage: val("CRIT_DAMAGE"), max: val("MAX_STACKS"),
                                                  duration: val("STACK_DURATION"), echo_cls: self.class_id("TonatiuhEcho") },
            "ValleyVanguard" => ImagineKind::ValleyVanguard { pulse: val("PULSE"), interval: val("INTERVAL") },
            "ValleyHunter" => ImagineKind::ValleyHunter { charge: val("CHARGE_PER_SKILL") },
            "DarkRiverFin" => ImagineKind::DarkRiverFin { reduction: val("REDUCTION") },
            other => return unsupported(format!("イマジン: {other}")),
        };
        let effect_never = ["GensaiNappo", "Olvera", "KingGilmy", "GoblinKing", "Dogolman", "VoidOgre", "DarkMistSwordsmanCaptain",
                            "TrickElder", "EvilHealer", "CabbageCruel", "KokuraiVanguardCaptain"].contains(&behaviour);
        Ok(SBeh::Imagine(Rc::new(ImagineData {
            buff_cls,
            buff_hooks,
            duration: p.fd("duration", 0.0),
            party_lockout: p.fd("PARTY_LOCKOUT", 0.0),
            refine: refine as i64,
            raw_live: !info.constant_raw,
            passive_raw: table(p.list("_passive_raw"))?,
            passive_final: table(p.list("_passive_final"))?,
            active_raw: table(p.list("_active_raw"))?,
            active_final: table(p.list("_active_final"))?,
            effect_never,
            kind,
        })))
    }

    fn make_skill(&mut self, info: &ClassInfo, props: &Props, in_character: bool) -> Res<Skill> {
        let behaviour = check_hooks(info)?;
        let beh = self.skill_beh(&behaviour, info)?;
        let d = skill_data(props, &mut self.names, &self.resource_names)?;
        let cls = self.classes.intern(&info.name);
        let hooks = hook_bits(&info.hooks) & !(if info.constant_raw { H_RAW } else { 0 });
        Ok(Skill {
            cls, d: Rc::new(d), beh, hooks, in_character,
            damage_weight: props.fd("damage_weight", 1.0),
            flat_damage: props.fo("flat_damage"),
            target_indices: None,
            k: Rc::new(SkillK::read(props)),
            props: Rc::new(props.clone()),
        })
    }

    fn mod_beh(&mut self, behaviour: &str, p: &Props, job_physical: bool) -> Res<Beh> {
        let module_value = |key: &str| -> f64 {
            let level = p.fd("level", 0.0) as usize;
            let values = p.get("VALUES").and_then(|v| v.get(key)).and_then(|v| v.as_array());
            match values {
                Some(vs) if !vs.is_empty() && level > 0 => vnum(&vs[level.min(vs.len()) - 1]),
                _ => 0.0,
            }
        };
        let _ = job_physical;
        Ok(match behaviour {
            "CrimsonGaugeConversion" => Beh::CrimsonGaugeConversion,
            "TwinStrikerCrimsonPassive" => Beh::TwinStrikerPassive,
            "StatNodeAbility" | "Module" | "ModuleLinkBonus" | "RefinementNode" | "KiwamiAdaptability" => Beh::Inert,
            "BurningCharge" => Beh::BurningCharge { chance: p.f("CHANCE") },
            "FlameArmorBreak" => Beh::FlameArmorBreak { v: p.f("DEFENSE_IGNORE") },
            "MultiFlameSlash" => Beh::MultiFlameSlash { per: p.f("PER_TARGET"), max: p.f("MAX_BONUS") },
            "FlameBreakingSlash" => Beh::FlameBreakingSlash { v: p.f("DMG_CRIT") },
            "RagingFlameEdge2" => Beh::RagingFlameEdge2 { per: p.f("RECAST_SPEED_PER_FAST") },
            "SoulFlame" => Beh::SoulFlame { thresholds: p.list("THRESHOLDS").iter().map(vnum).collect(), up: p.f("ATK_UP") },
            "FlameSecretArt" => Beh::FlameSecretArt {
                hits: p.f("HITS"), ext: p.f("EXTENSION"), max_ext: p.f("MAX_EXTENSION"), fraction: p.f("CHARGE_FRACTION"),
                base: p.f("BASE_REDUCTION"), max_red: p.f("MAX_REDUCTION"),
            },
            "RagingFlameEdge1" => {
                let watched = p.list("WATCHED");
                if watched.len() != 1 || watched[0].as_str() != Some("hp") { return unsupported("RagingFlameEdge1.WATCHED"); }
                Beh::RagingFlameEdge1 { loss: p.f("LOSS_FRACTION"), duration: p.f("DURATION"), cap: p.f("CAP") }
            }
            "EndingFlame" => Beh::EndingFlame { duration: p.f("DURATION") },
            "FlameContract" => Beh::FlameContract { up: p.f("GAUGE_UP"), cost: p.f("COST_RATE") },
            "FallingFlameDanceFirst" => Beh::FallingFlameDanceFirst { uses: p.f("USES_PER_DERIVE") },
            "CrimsonImpactCombo" => Beh::CrimsonImpactCombo { per: p.f("DAMAGE_PER_PERCENT") },
            "FlameAreaHaste" => Beh::FlameAreaHaste { per: p.f("GAUGE_UP_PER_SPEED") },
            "FlameFocus" => Beh::FlameFocus { threshold: p.f("THRESHOLD"), per: p.f("DAMAGE_PER_SPEED") },
            "CrossRush" => Beh::CrossRush { duration: p.f("DURATION"), bonus: p.f("CHARGE_BONUS") as i32 },
            "BurnAttack" => Beh::BurnAttack { v: p.f("FIRE_ELEMENT_BONUS") },
            "CrimsonResolve" => Beh::CrimsonResolve { v: p.f("FIRE_ELEMENT_BONUS") },
            "InfernoMastery" => Beh::InfernoMastery { souls: p.f("SOUL_STACKS"), up: p.f("STRENGTH_UP") },
            "FlameChain" => Beh::FlameChain { per: p.f("PER_HIT"), cap: p.f("CAP") },
            "EruptionFlameDance" => Beh::EruptionFlameDance { base: p.f("BASE_RATIO") },
            "FallenFlameFate" => Beh::FallenFlameFate { max: p.f("MAX_CONSUMED"), per: p.f("FIRE_ELEMENT_BONUS_PER_STACK") },
            "FlameCrit" => Beh::FlameCrit { threshold: p.f("GAUGE_THRESHOLD"), up: p.f("FIRE_ATK_UP") },
            "FlameFlash" => Beh::FlameFlash { threshold: p.f("CRIT_THRESHOLD") },
            "FallingFlameDanceSecond" => Beh::FallingFlameDanceSecond { v: p.f("FIRE_ELEMENT_BONUS"), area: p.f("FLAME_AREA_BONUS") },
            "FlameAcceleration" => Beh::FlameAcceleration { v: p.f("ATTACK_SPEED") },
            "FlameDanceUltimate" => Beh::FlameDanceUltimate { base: p.f("BASE_CHANCE"), divisor: p.f("FAST_DIVISOR"), stacks: p.f("STACKS_PER_SPIN") },
            "Starfire" => Beh::Starfire { duration: p.f("DURATION"), cap: p.f("CAP") },
            "FlameAreaSpiritFire" => Beh::FlameAreaSpiritFire { fe: p.f("FRAME_ENERGY_UP"), dmg: p.f("DAMAGE_UP") },
            "SpiritFireHarvest" => Beh::SpiritFireHarvest { fe: p.f("FRAME_ENERGY") },
            "DamageTypeBoost" => Beh::DamageTypeBoost { physical: p.s("DAMAGE_TYPE") == Some("physical"), v: module_value("_type_damage") },
            "SpecialDamageBoost" => {
                if p.s("SKILL_TYPE") != Some("special") { return unsupported("SpecialDamageBoost.SKILL_TYPE"); }
                Beh::SpecialDamageBoost { v: module_value("_special_element") }
            }
            "EliteStrike" => Beh::EliteStrike { v: module_value("_elite_dmg") },
            "EliteFood" => Beh::EliteStrike { v: p.f("ELITE_DMG") },
            "BattleWillCore" => Beh::BattleWillCore,
            "IllusionCollapseCore" => Beh::IllusionCollapseCore,
            "ImagineManifestCore" => Beh::ImagineManifestCore,
            "Inspiration" => Beh::Inspiration,
            "MeritMarksCore" => Beh::MeritMarksCore,
            "StackingBurstCore" => Beh::StackingBurstCore,
            "ElementSymphonyCore" => Beh::ElementSymphonyCore,
            "Weaken" => Beh::Weaken { v: p.f("DMG_GENMOU") },
            "GenmuTwoPiece" => {
                if p.s("TARGET_SKILL") != Some("burning_cross") { return unsupported("GenmuTwoPiece"); }
                Beh::GenmuTwoPiece { max: p.f("MAX_FINAL_DMG_BONUS"), below: p.f("MAX_BELOW_HP_RATIO") }
            }
            "GenmuFourPiece" | "KyoshokuTwoPiece" | "KyoshokuFourPiece" | "S4CrimsonTwoPiece" => {
                let names: Vec<u32> = match p.get("TARGET_SKILLS") {
                    Some(Value::Array(a)) => a.iter().map(|x| self.names.intern(x.as_str().unwrap())).collect(),
                    _ => vec![self.names.intern(p.s("TARGET_SKILL").unwrap())],
                };
                let (field, amount) = match behaviour {
                    "GenmuFourPiece" => ("defense_ignore", p.f("DEFENSE_IGNORE")),
                    "KyoshokuTwoPiece" => ("skill_dmg_bonus", p.f("DAMAGE_UP")),
                    "KyoshokuFourPiece" => ("defense_ignore_crit", p.f("DEFENSE_IGNORE_CRIT")),
                    _ => ("defense_ignore", p.f("DEFENSE_IGNORE")),
                };
                Beh::SkillFinal { names, field: crate::fields::FinalStat::field_index(field).unwrap(), amount }
            }
            "FinalRateBonus" => {
                let Some(field) = crate::fields::FinalStat::field_index(p.s("field").unwrap()) else { return unsupported("FinalRateBonus.field") };
                Beh::FinalRateBonus { field, amount: p.f("amount") }
            }
            "AmpBonus" | "SkillTypeAmpBonus" | "ChannelAmpBonus" | "BuffActiveAmpBonus" => {
                let physical = p.s("damage_type") == Some("physical");
                let cond = match behaviour {
                    "AmpBonus" => AmpCond::Always,
                    "SkillTypeAmpBonus" => AmpCond::SkillType(SkillType::parse(p.s("skill_type"))),
                    "ChannelAmpBonus" => AmpCond::Channel,
                    _ => AmpCond::BuffActive(u32::MAX - 1 - self.names.intern(p.s("skill_name").unwrap())),
                };
                Beh::AmpBonus { physical, amount: p.f("amount"), cond }
            }
            "LuckyAmpBonus" => Beh::LuckyAmpBonus { physical: p.s("damage_type") == Some("physical"), amount: p.f("amount") },
            "UnityPower" => Beh::UnityPower { up: p.f("DAMAGE_UP") },
            // ファスト・器用さの分は `modify_raw`（定数。ひな形に入っている）
            "VowRite" => match p.s("stat") {
                Some("fast") | Some("mastery") => Beh::Inert,
                Some(name) => {
                    let Some(field) = crate::fields::FinalStat::field_index(name) else { return unsupported("VowRite.stat") };
                    Beh::FinalRateBonus { field, amount: p.f("amount") }
                }
                None => return unsupported("VowRite.stat"),
            },
            "VerdantOracle" => Beh::VerdantOracle { rate: p.f("RATE") * p.f("MULTIPLIER") },
            "KiwamiDamageAmp" => Beh::KiwamiDamageAmp { amount: module_value("_stack_dmg"), chance: p.f("CHANCE"), duration: p.f("DURATION"), cap: p.f("CAP") },
            "KiwamiHpWave" => Beh::KiwamiHpWave { amount: module_value("_highest_stat"), duration: p.f("DURATION") },
            "SixthSenseX1" => Beh::SixthSenseX1 { crit_damage: p.f("CRIT_DAMAGE") },
            "SixthSenseX4" => Beh::SixthSenseX4 { stage_bonus: p.f("STAGE_BONUS"), final_dmg: p.f("FINAL_DMG") },
            "SixthSenseX6" => Beh::SixthSenseX6 { up: p.f("GAUGE_UP") },
            "SixthSenseX7" => Beh::SixthSenseX7 { per: p.f("PER_EXTRA_TARGET"), max: p.f("MAX_BONUS") },
            "SixthSenseX8" => Beh::SixthSenseX8 { spins: p.f("SPINS"), reduction: p.f("REDUCTION") },
            "SingularityX1" => Beh::SingularityX1 { v: p.f("DMG_GENMOU") },
            "SingularityX2" => Beh::SingularityX2 { axe_hit_share: p.f("AXE_SPIRAL_HIT_SHARE") },
            "SingularityX3" => Beh::SingularityX3 { crit_damage: p.f("CRIT_DAMAGE_PER_RATE") },
            "SingularityX4" => Beh::SingularityX4 { v: p.f("DMG_GENMOU") },
            "LinkBonds" => Beh::LinkBonds,
            "RefinementFlourish" => Beh::RefinementFlourish { rate: p.f("RATE") },
            "DreamArrowRainCore" => Beh::DreamArrowRainCore { icd: p.f("ICD"), max: p.f("MAX_COUNT"), reset: p.f("RESET"), special: p.f("SPECIAL_REDUCTION") },
            "Imprint" => {
                let effect = p.get("effect").ok_or_else(|| Unsupported("Imprint.effect".into()))?;
                if effect.get("kind").and_then(|k| k.as_str()) == Some("skill_damage") {
                    let prefix = effect.get("target").and_then(|t| t.as_str()).map(Rc::from);
                    Beh::ImprintSkill { prefix, value: p.f("value") }
                } else { Beh::Inert }
            }
            // 双炎型
            "FormlessRank" => Beh::FormlessRank,
            "TwinStrikerFormlessPassive" => Beh::TwinStrikerPassive,
            "FlameAxePact" => Beh::FlameAxePact,
            "FlameWheelReturn" => Beh::FlameWheelReturn,
            "SpiritFireReturn" => Beh::SpiritFireReturn,
            "CrimsonBlowDerive" => Beh::CrimsonBlowDerive,
            "EruptionBreakLuck" => Beh::EruptionBreakLuck,
            "EruptionLuck" => Beh::EruptionLuck,
            "FormlessStrengthSoul" => Beh::FormlessStrengthSoul,
            "FormlessLuckySoul" => Beh::FormlessLuckySoul { per_rank: p.fd("LUCKY_DMG_PER_RANK", 0.0) },
            "FlameAssault" => Beh::FlameAssault,
            "DoubleInferno" => Beh::DoubleInferno,
            "FlareBurstInferno" => Beh::FlareBurstInferno,
            "Inferno" => Beh::Inferno,
            "JakumetsuHellfire" => Beh::JakumetsuHellfire,
            "SupremeBattlefield" => Beh::SupremeBattlefield,
            "BurnAcceleration" => Beh::BurnAcceleration,
            "LuckyBlade" => Beh::LuckyBlade,
            "FormlessEndingFlame" => Beh::FormlessEndingFlame,
            "HellfireMeteor" => Beh::HellfireMeteor { per_stage: p.list("METEORS_PER_STAGE").iter().map(vnum).collect() },
            "EruptionFlame" => Beh::EruptionFlame,
            "FormlessCombo" => Beh::FormlessCombo,
            "EruptionCombo" => Beh::EruptionCombo,
            "EruptionLucky" => Beh::EruptionLucky,
            "FormlessStarfire" => Beh::FormlessStarfire,
            "SixthSenseX3" => Beh::SixthSenseX3,
            "FormlessKyoshokuTwoPiece" => Beh::FormlessKyoshokuTwoPiece,
            "FormlessKyoshokuFourPiece" => Beh::FormlessKyoshokuFourPiece,
            "FormlessGenmuTwoPiece" => Beh::FormlessGenmuTwoPiece,
            "FormlessGenmuFourPiece" => Beh::FormlessGenmuFourPiece,
            "S4FormlessTwoPiece" => Beh::S4FormlessTwoPiece,
            "S4FormlessFourPiece" => Beh::S4FormlessFourPiece,
            _ => return unsupported(format!("未対応の Modifier: {behaviour}")),
        })
    }

    fn template(&mut self, suffix: &str) -> Res<Skill> {
        let Some(id) = self.classes.find(suffix) else { return unsupported(format!("ひな形が無い: {suffix}")) };
        let info = self.classes.info[&id].clone();
        let props = (*info.props).clone();
        self.make_skill(&info, &props, false)
    }

    fn class_id(&mut self, suffix: &str) -> u32 {
        match self.classes.find(suffix) { Some(id) => id, None => self.classes.intern(&format!("?{suffix}")) }
    }

    fn resource(&self, name: &str) -> Res<usize> {
        self.resource_names.iter().position(|r| r == name).ok_or_else(|| Unsupported(format!("リソースが無い: {name}")))
    }
}

pub fn load(text: &str) -> Res<Character> {
    let v: Value = serde_json::from_str(text).map_err(|e| Unsupported(format!("JSON: {e}")))?;
    if v["format"].as_i64() != Some(1) { return unsupported("形式の版が違う"); }
    let mut ld = Loader { v: &v, classes: Classes::default(), names: Names::default(), resource_names: Vec::new() };
    ld.names.intern("");   // NO_NAME
    let _ = ld.v;

    // クラス
    if let Some(Value::Object(m)) = v.get("classes") {
        for c in m.values() { ld.classes.read_class(c); }
    }
    let mods_json = v["modifiers"].as_array().unwrap();
    let mod_infos: Vec<Rc<ClassInfo>> = mods_json.iter().map(|m| ld.classes.read_class(m)).collect();

    // ジョブ
    let j = &v["job"];
    let conv = &v["conversion"];
    let season = &v["season"];
    let formless = match j["id"].as_str() {
        Some("twin_striker_crimson") => false,
        Some("twin_striker_formless") => true,
        _ => return unsupported("ジョブ"),
    };
    let main_stat = match j["main_stat"].as_str() {
        Some("strength") => Some(MainStat::Strength), Some("agility") => Some(MainStat::Agility),
        Some("intellect") => Some(MainStat::Intellect), None => None, Some(x) => return unsupported(format!("main_stat {x}")),
    };
    let mut target_tags = Vec::new();
    for t in season["target_tags"].as_array().unwrap() {
        let name = ld.names.intern(t[0].as_str().unwrap());
        let tag = match t[1].as_str().unwrap() { "area" => Tag::Area, "full" => Tag::Full, _ => Tag::Single };
        target_tags.push((name, tag));
    }
    let job = Job {
        physical: j["damage_type"].as_str() == Some("physical"),
        element: Elem::parse(j["element"].as_str().unwrap()),
        main_stat,
        main_stat_rate: vnum(&j["main_stat_rate"]),
        fast_to_attack_speed: vnum(&j["fast_to_attack_speed"]),
        fast_to_chant_speed: vnum(&j["fast_to_chant_speed"]),
        mastery_element_bonus_rate: vnum(&j["mastery_element_bonus_rate"]),
        endurance_to_hp_rate: vnum(&j["endurance_to_hp_rate"]),
        conv: Conversion {
            crit_den: vnum(&conv["crit_denominator"]), fast_den: vnum(&conv["fast_denominator"]),
            luck_den: vnum(&conv["luck_denominator"]), mastery_den: vnum(&conv["mastery_denominator"]),
            versatility_den: vnum(&conv["versatility_denominator"]), element_den: vnum(&conv["element_denominator"]),
            amp_den: vnum(&conv["amp_denominator"]), agility_to_fast: vnum(&conv["agility_to_fast"]),
            crit_base: vnum(&conv["crit_base"]), luck_base: vnum(&conv["luck_base"]), mastery_base: vnum(&conv["mastery_base"]),
        },
        defense_physical: vnum(&season["defense_physical"]),
        defense_magic: vnum(&season["defense_magic"]),
        season_defense: num(&season["season_defense"]),
        season_defense_den: vnum(&season["season_defense_denominator"]),
        target_tags,
        flame_spin_overlap_drops: season["flame_spin_overlap_drops"].as_bool().unwrap_or(true),
        flame_spin_max_active: season["flame_spin_max_active"].as_u64().unwrap_or(0) as usize,
        flame_spin_lifetime: season["flame_spin_lifetime"].as_f64().unwrap_or(0.0),
        imagine_buff_delay: vnum(&season["imagine_buff_delay"]),
    };

    // ひな形
    let mut working_template = WorkingStat::default();
    for (k, x) in v["working_template"].as_object().unwrap() {
        match (WorkingStat::field_index(k), num(x)) {
            (Some(i), Some(val)) => *working_template.field_mut(i) = val,
            _ => {}
        }
    }

    // リソース
    let mut resources = Vec::new();
    for r in v["resources"].as_array().unwrap() {
        ld.resource_names.push(r["name"].as_str().unwrap().to_string());
        resources.push(Resource { current: vnum(&r["current"]), maximum: vnum(&r["maximum"]) });
    }

    // スキル（0 は NO_SKILL）
    let no_skill_props = Props::new();
    let mut skills = vec![Skill {
        cls: ld.classes.intern("model.damage_context.NO_SKILL"),
        d: Rc::new(skill_data(&no_skill_props, &mut ld.names, &[])?),
        beh: SBeh::Plain, hooks: 0, in_character: false, damage_weight: 1.0, flat_damage: None,
        target_indices: None, k: Rc::new(SkillK::default()), props: Rc::new(no_skill_props),
    }];
    let skill_positions: Vec<usize> = v["skills"].as_array().unwrap().iter().map(|x| x.as_u64().unwrap() as usize).collect();
    let mut skill_of_mod = vec![None; mods_json.len()];
    let mut equipped = Vec::new();
    for &pos in &skill_positions {
        let info = mod_infos[pos].clone();
        let props = match mods_json[pos].get("props") { Some(Value::Object(m)) => m.clone(), _ => Props::new() };
        let skill = ld.make_skill(&info, &props, true)?;
        skills.push(skill);
        skill_of_mod[pos] = Some(skills.len() - 1);
        equipped.push(skills.len() - 1);
    }

    // 味方が使うイマジン（装備していないスキルとして持つ）
    let mut ally_imagine: HashMap<usize, (usize, f64, f64, f64)> = HashMap::new();
    if let Some(list) = v.get("ally_imagines").and_then(|x| x.as_array()) {
        for item in list {
            let desc = &item["imagine"];
            let info = ld.classes.read_class(desc);
            let props = match desc.get("props") { Some(Value::Object(m)) => m.clone(), _ => Props::new() };
            let skill = ld.make_skill(&info, &props, false)?;
            if !matches!(skill.beh, SBeh::Imagine(_)) { return unsupported("味方のイマジン"); }
            skills.push(skill);
            ally_imagine.insert(item["ally"].as_u64().unwrap() as usize,
                                (skills.len() - 1, vnum(&item["interval"]), vnum(&item["start"]), vnum(&item["strength"])));
        }
    }
    let ally_positions: Vec<usize> = v["allies"].as_array().unwrap().iter().map(|x| x.as_u64().unwrap() as usize).collect();
    let resonance_present = ally_positions.iter().any(|&a| {
        mod_infos[a].mro.iter().any(|&c| ld.classes.names[c as usize].ends_with(".BeatPerformerResonance"))
    });
    let season_id = season["id"].as_str().unwrap_or("").to_string();
    let blocks_party_it = v["factor_modifiers"].as_array().unwrap().iter()
        .any(|x| mods_json[x.as_u64().unwrap() as usize].get("props").and_then(|p| p.get("blocks_party_infinite_thought")).and_then(|b| b.as_bool()).unwrap_or(false));

    // Modifier
    let mut mods = Vec::new();
    for (i, m) in mods_json.iter().enumerate() {
        let info = &mod_infos[i];
        let hooks = hook_bits(&info.hooks) & !(if info.constant_raw { H_RAW } else { 0 });
        let beh = match skill_of_mod[i] {
            Some(s) => Beh::Skill(s),
            None => {
                // フックが無ければ振る舞いは要らない（双炎型の `on_formless_rank_gain` などはビットを持たないので名前で見る）
                let other = info.hooks.iter().any(|h| FORMLESS_ONLY_HOOKS.contains(&h.as_str()));
                if hooks == 0 && !other {
                    Beh::Inert
                } else {
                    let behaviour = check_hooks(info)?;
                    let props = match m.get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
                    match behaviour.as_str() {
                        "InfiniteThoughtLateChant" => {
                            if blocks_party_it { return unsupported("自分の無限思考"); }
                            Beh::Ally(Rc::new(super::allies::AllyKind::LateChant {
                                amount: props.f("MASTERY") * props.f("stacks"), interval: props.f("ultimate_interval"),
                                start: props.f("ultimate_start"), duration: props.f("DOUBLE_DURATION"),
                                buff_cls: ld.class_id("InfiniteThoughtLateChant.LateChantDouble"),
                            }))
                        }
                        "BeatPerformerResonance" => Beh::Ally(Rc::new(super::allies::AllyKind::Resonance {
                            amount: props.f("intellect") * props.f("RATE"), interval: props.f("passionate_interval"),
                            chant: props.f("chant"), rage_per_minute: props.f("rage_per_minute"),
                            encore_interval: props.f("encore_interval"), start: props.f("start"),
                            double_duration: props.f("DOUBLE_DURATION"), rage_tick: props.f("RAGE_TICK"),
                            rage_extension: props.f("RAGE_EXTENSION"), overload_duration: props.f("OVERLOAD_DURATION"),
                            double_cls: ld.class_id("BeatPerformerResonance.ResonanceDouble"),
                            overload_cls: ld.class_id("BeatPerformerResonance.ResonanceOverload"),
                        })),
                        "BeatPerformerFinale" => {
                            let in_season = props.list("SEASONS").iter().any(|x| x.as_str() == Some(season_id.as_str()));
                            Beh::Ally(Rc::new(super::allies::AllyKind::Finale {
                                active: in_season && !resonance_present,
                                amount: props.f("intellect") * props.f("RATE"), interval: props.f("encore_interval"),
                                extension: props.f("extension"), start: props.f("start"), duration: props.f("DURATION"),
                                ext_rate: props.f("EXTENSION_RATE"), buff_cls: ld.class_id("BeatPerformerFinale.FinaleBuff"),
                            }))
                        }
                        "AllyImagine" => {
                            let Some(&(skill, interval, start, strength)) = ally_imagine.get(&i) else { return unsupported("味方のイマジンが無い") };
                            Beh::Ally(Rc::new(super::allies::AllyKind::Imagine { skill, interval, start, strength }))
                        }
                        _ => ld.mod_beh(&behaviour, &props, job.physical)?,
                    }
                }
            }
        };
        let hooks = match beh { Beh::Skill(s) => skills[s].hooks, _ => hooks };
        mods.push(ModEntry { beh, cls: ld.classes.intern(&info.name), hooks, affects_recast_speed: info.affects_recast_speed, stacks: 1.0 });
    }
    // 影のキャラクターだけが持つ Modifier（武器改造の効果を足した影）は本来のフックの並びに入れない
    let base_count = v.get("base_modifier_count").and_then(|x| x.as_u64()).map_or(mods.len(), |n| n as usize);
    let list = |bit: u32| -> Vec<usize> { (0..base_count).filter(|&i| mods[i].hooks & bit != 0).collect() };
    let settled = list(H_SETTLED);
    let (raw, final_, hit, cast, gain, spend, bstart, kill, adjust) =
        (list(H_RAW), list(H_FINAL), list(H_HIT), list(H_CAST), list(H_RGAIN), list(H_RSPEND), list(H_BSTART), list(H_KILL), list(H_ADJUST));
    let indices = |key: &str| -> Vec<usize> { v[key].as_array().unwrap().iter().map(|x| x.as_u64().unwrap() as usize).collect() };
    let factor_modifiers = indices("factor_modifiers");
    let factors = indices("factors");
    let abilities = indices("abilities");
    let equipment_modifiers = indices("equipment_modifiers");

    // コンテンツの数
    let mut cc = CharContent::default();
    cc.imagine_state_key = (0..skills.len())
        .map(|i| (0..=i).find(|&j| skills[j].d.name == skills[i].d.name).unwrap())
        .collect();
    cc.r_hp = ld.resource("hp")?;
    cc.r_frame_energy = ld.resource("frame_energy")?;
    cc.r_frame_soul = ld.resource("frame_soul")?;
    cc.r_crimson_gauge = ld.resource("crimson_gauge")?;
    cc.r_stamina = ld.resource("stamina")?;
    let nm = &mut ld.names;
    cc.n = KnownNames {
        burning_rush: nm.intern("burning_rush"), burning_cross: nm.intern("burning_cross"), lava_impact: nm.intern("lava_impact"),
        crimson_impact: nm.intern("crimson_impact"), blaze_axe: nm.intern("blaze_axe"), ignition: nm.intern("ignition"),
        vortex_impact: nm.intern("vortex_impact"), eruption: nm.intern("eruption"), flame_spin: nm.intern("flame_spin"),
        blazing_swing: nm.intern("blazing_swing"), wrath_axe: nm.intern("wrath_axe"), axe_spiral: nm.intern("axe_spiral"),
    };
    let c = KnownClasses {
        ignition_buff: ld.class_id("Ignition.Buff"), ignition_lead: ld.class_id("Ignition.FrameEnergyLead"),
        gear_buff: ld.class_id("BurningGear.Buff"), vortex_buff: ld.class_id("VortexImpact.Buff"),
        lifesteal: ld.class_id("LifestealBuff"), flame_area_zone: ld.class_id("FlameAreaZone"),
        cross_rush_buff: ld.class_id("CrossRushBuff"), starfire_stack: ld.class_id("StarfireStack"),
        rage1_stack: ld.class_id("RagingFlameEdge1Stack"), ending_flame_buff: ld.class_id("EndingFlameBuff"),
        damage_amp_stack: ld.class_id("DamageAmpStack"), hp_wave_stack: ld.class_id("HpWaveStack"),
        special_hit_stack: ld.class_id("SpecialHitStack"), lingering_buff: ld.class_id("LingeringBuff"),
        gale_buff: ld.class_id("GaleBuff"), specialist_buff: ld.class_id("SpecialistBuff"),
        flame_spin: ld.class_id("FlameSpin"), flame_area: ld.class_id("FlameArea"), crimson_impact: ld.class_id("CrimsonImpact"),
        final_strike: ld.class_id("FinalStrike"), eruption: ld.class_id("Eruption"), dream_arrow: ld.class_id("DreamArrowS4"),
        wrath_follow: [ld.class_id("WrathAxeStage2"), ld.class_id("WrathAxeStage3"), ld.class_id("WrathAxeStage4")],
        will_shock: ld.class_id("WillShock"), tenfold_roar: ld.class_id("TenfoldRoar"),
        illusion_impact: ld.class_id("IllusionImpact"), erosion_buff: ld.class_id("ErosionBuff"),
        burst_buff: ld.class_id("BurstBuff"), imagine_proc: ld.class_id("ImagineProc"),
    };
    cc.c = c;
    for (suffix, cls) in [("FlameSpin", c.flame_spin), ("FlameArea", c.flame_area), ("CrimsonImpact", c.crimson_impact),
                          ("FinalStrike", c.final_strike), ("Eruption", c.eruption), ("DreamArrowS4", c.dream_arrow),
                          ("WrathAxeStage2", c.wrath_follow[0]), ("WrathAxeStage3", c.wrath_follow[1]),
                          ("WrathAxeStage4", c.wrath_follow[2]), ("WillShock", c.will_shock),
                          ("TenfoldRoar", c.tenfold_roar), ("IllusionImpact", c.illusion_impact),
                          ("ImagineProc", c.imagine_proc), ("MoonCurse", ld.class_id("MoonCurse")),
                          ("TonatiuhEcho", ld.class_id("TonatiuhEcho")),
                          ("StreamShadowBurst", ld.class_id("StreamShadowBurst"))] {
        let t = ld.template(suffix)?;
        cc.templates.insert(cls, t);
    }

    let has_class = |list: &[usize], suffix: &str, classes: &Classes| -> bool {
        let Some(id) = classes.find(suffix) else { return false };
        list.iter().any(|&m| classes.is_a(mods[m].cls, id))
    };
    cc.has_crimson_resolve = has_class(&abilities, "CrimsonResolve", &ld.classes);
    cc.has_inferno_mastery = has_class(&abilities, "InfernoMastery", &ld.classes);
    cc.has_impact_combo = has_class(&abilities, "CrimsonImpactCombo", &ld.classes);
    // 心相晶のノード（装備している投影のものだけが factor_modifiers にある。名前はクラスの短い名前）
    let mut node_props: HashMap<String, Props> = HashMap::new();
    for &f in &factor_modifiers {
        let name = short(&mod_infos[f].name).to_string();
        let props = match mods_json[f].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
        node_props.insert(name, props);
    }
    let has = |n: &str| node_props.contains_key(n);
    let np = |n: &str, k: &str| -> f64 { node_props.get(n).map(|p| p.fd(k, 0.0)).unwrap_or(0.0) };
    cc.node_lucky = has("LuckyArrows");
    cc.node_mastery = has("MasteryArrows");
    cc.node_raid = has("Raid");
    cc.node_volley = has("Volley");
    cc.node_lingering = has("Lingering");
    cc.node_gale = has("Gale");
    cc.node_specialist = has("Specialist");
    cc.node_chasing = has("ChasingArrows");
    cc.node_sharp = has("SharpArrows");
    cc.raid_special = np("Raid", "SPECIAL_REDUCTION");
    cc.volley_icd = np("Volley", "ICD");
    cc.volley_mult = np("Volley", "COUNT_MULTIPLIER");
    cc.lingering = (np("Lingering", "DURATION"), np("Lingering", "DMG_GENMOU"));
    cc.gale = (np("Gale", "DURATION"), np("Gale", "DMG_GENMOU"));
    cc.specialist = (np("Specialist", "DURATION"), np("Specialist", "FINAL_DMG"), np("Specialist", "PER_ARROW"));
    cc.chasing_extra = np("ChasingArrows", "EXTRA");
    {
        let core = |k: &str| -> f64 {
            for name in ["BattleWillCore", "IllusionCollapseCore", "ImagineManifestCore", "Inspiration", "MeritMarksCore",
                         "StackingBurstCore", "ElementSymphonyCore"] {
                if let Some(p) = node_props.get(name) { if let Some(x) = p.fo(k) { return x; } }
            }
            0.0
        };
        let cls_f = |suffix: &str, k: &str| -> f64 {
            ld.classes.find(suffix).and_then(|id| ld.classes.info.get(&id)).map(|i| i.props.fd(k, 0.0)).unwrap_or(0.0)
        };
        let mut p = super::patterns::Pat::default();
        p.nodes = node_props.keys().cloned().collect();
        p.will_max = core("MAX_STACKS"); p.will_interval = core("INTERVAL");
        p.pain_interval = np("StandFirm", "INTERVAL");
        p.sixfold_min = cls_f("SixfoldQuake", "MIN_STACKS"); p.sixfold_hp = np("SixfoldQuake", "HP_RATE");
        p.boiling_def = np("BoilingSpirit", "DEFENSE_RATE");
        p.tenfold_min = np("TenfoldCollapse", "MIN_STACKS"); p.tenfold_interval = np("TenfoldCollapse", "INTERVAL");
        p.tenfold_hp = np("TenfoldCollapse", "HP_RATE"); p.tenfold_def = np("TenfoldCollapse", "DEFENSE_RATE");
        p.shock_ratio = cls_f("WillShock", "RATIO"); p.shock_mastery_per = cls_f("WillShock", "MASTERY_PER_RATE");
        p.shock_mastery_cap = cls_f("WillShock", "MASTERY_CAP"); p.shock_per_stack = cls_f("WillShock", "PER_STACK");
        p.ic_recast = core("RECAST"); p.ic_ratio = cls_f("IllusionImpact", "RATIO");
        p.precise = (np("Precise", "PER_RATE"), np("Precise", "CAP")); p.swift = (np("Swift", "PER_RATE"), np("Swift", "CAP"));
        p.fortunate = (np("Fortunate", "RATIO_PER_RATE"), np("Fortunate", "CAP")); p.violent_cap = np("Violent", "CAP");
        p.chain = (np("Chain", "BASE_CHANCE"), np("Chain", "STEP")); p.chain_mean = np("Chain", "MEAN_CHANCE");
        p.quick = (np("Quick", "RECAST"), np("Quick", "MULTIPLIER")); p.charged = (np("Charged", "RECAST"), np("Charged", "MULTIPLIER"));
        p.erosion = (np("Erosion", "DURATION"), np("Erosion", "DMG_GENMOU"));
        p.gap = np("Gap", "MULTIPLIER"); p.ends = np("Ends", "MULTIPLIER"); p.final_collapse = np("FinalCollapse", "MULTIPLIER");
        p.im_element = core("ELEMENT_BONUS"); p.im_non_imagine = core("NON_IMAGINE_MULTIPLIER");
        p.ordinary = np("Ordinary", "DMG_GENMOU");
        p.weaken_duration = np("Weaken", "DURATION");
        p.chain_link = (np("ChainLink", "PER_STACK"), np("ChainLink", "DURATION"), np("ChainLink", "MAX_STACKS"));
        p.cycle = (np("Cycle", "PERIOD"), np("Cycle", "DURATION"), np("Cycle", "ELEMENT_BONUS"));
        p.harmony = np("Harmony", "ELEMENT_BONUS"); p.refine = np("Refine", "RATE");
        p.overflow = (np("Overflow", "THRESHOLD"), np("Overflow", "STEP"), np("Overflow", "PER_POINT"));
        p.burst = (np("Burst", "MAX_MARKS"), np("Burst", "PER_MARK"), np("Burst", "DURATION"));
        p.has_consumables = v["consumables_present"].as_bool().unwrap_or(false);
        p.insp_dmg = core("DMG_GENMOU");
        p.blessing = (np("Blessing", "MAIN_STAT_UP"), np("Blessing", "ATK_UP")); p.armor_break = np("ArmorBreak", "DMG_GENMOU");
        p.amplified = np("Amplified", "MULTIPLIER");
        p.climax = (np("Climax", "PERIOD"), np("Climax", "DURATION"), np("Climax", "MULTIPLIER"));
        p.mm_interval = core("INTERVAL"); p.mm_lifetime = core("LIFETIME"); p.mm_atk = core("ATK_PER_STACK");
        p.mm_threshold = core("THRESHOLD");
        p.crit_chant = np("CriticalChant", "PER_STACK"); p.crit_speed = np("CriticalSpeed", "PER_STACK");
        p.crit_attr = np("CriticalAttribute", "PER_STACK"); p.deploy = np("Deploy", "INITIAL");
        p.accumulate = (np("Accumulate", "INTERVAL"), np("Accumulate", "ATK_PER_STACK")); p.gust = np("Gust", "INTERVAL");
        p.golden = (np("GoldenHour", "LOW"), np("GoldenHour", "HIGH"), np("GoldenHour", "MULTIPLIER"));
        p.sequence = (np("Sequence", "STACKS"), np("Sequence", "MULTIPLIER"));
        p.reckoning = (np("Reckoning", "AFTER"), np("Reckoning", "DMG_GENMOU"));
        p.sb_hits = core("HITS_PER_STACK"); p.sb_max = core("MAX_STACKS"); p.sb_stack_dur = core("STACK_DURATION");
        p.sb_burst_dur = core("BURST_DURATION"); p.sb_stack_atk = core("STACK_ATK"); p.sb_burst_atk = core("BURST_ATK");
        p.haste = np("Haste", "CHANT_SPEED"); p.chant = (np("Chant", "PER_STACK"), np("Chant", "BURST"));
        p.break_up = np("Break", "ATK_UP"); p.quick_drive = np("QuickDrive", "REDUCTION"); p.engage = np("Engage", "EXTENSION");
        p.engage_melee = np("Engage", "MELEE_COUNT");
        p.surge = np("Surge", "MULTIPLIER"); p.double = np("Double", "MULTIPLIER");
        p.deep_store = (np("DeepStore", "EXTRA"), np("DeepStore", "BURST_ATK")); p.afterglow = np("Afterglow", "STACKS");
        p.finale = (np("Finale", "PER_STACK"), np("Finale", "BURST"));
        p.es_per = core("PER_STACK"); p.es_duration = core("DURATION");
        p.tempo = np("Tempo", "PER_STACK"); p.power = np("Power", "PER_STACK"); p.sustain = np("Sustain", "EXTRA");
        p.reprise = np("Reprise", "EXTRA"); p.echo = (np("Echo", "BASE_CHANCE"), np("Echo", "STEP")); p.echo_mean = np("Echo", "MEAN_CHANCE");
        p.strong_beat = np("StrongBeat", "MULTIPLIER"); p.grand_finale = np("GrandFinale", "MULTIPLIER");
        p.perfect = (np("Perfect", "STACKS"), np("Perfect", "HOLD"), np("Perfect", "DURATION"), np("Perfect", "MULTIPLIER"));
        p.quartet = (np("Quartet", "STACKS"), np("Quartet", "DMG_GENMOU"));
        cc.pat_raised_extra = np("RaisedLimit", "EXTRA");
        cc.pat = p;
    }
    let cp = |suffix: &str, key: &str, classes: &Classes| -> f64 {
        classes.find(suffix).and_then(|id| classes.info.get(&id)).map(|i| i.props.fd(key, 0.0)).unwrap_or(0.0)
    };
    cc.dream_arrow_ratio = cp("DreamArrowS4", "RATIO", &ld.classes);
    cc.dream_arrow_first = cp("DreamArrowS4", "FIRST_DELAY", &ld.classes);
    cc.dream_arrow_interval = cp("DreamArrowS4", "INTERVAL", &ld.classes);
    cc.final_strike.0 = cp("FinalStrike", "FINAL_DMG_PER_CRIT", &ld.classes);
    cc.final_strike.1 = cp("FinalStrike", "FINAL_DMG_CAP", &ld.classes);
    cc.ignition_frame_energy_up = cp("Ignition", "FRAME_ENERGY_UP", &ld.classes);
    cc.starfire_atk = cp("StarfireStack", "FIRE_ELEMENT_ATK", &ld.classes);
    cc.ending_flame_v = cp("EndingFlameBuff", "FIRE_ELEMENT_BONUS", &ld.classes);
    cc.cross_rush_up = cp("CrossRushBuff", "DAMAGE_UP", &ld.classes);
    cc.rage1_crit = cp("RagingFlameEdge1Stack", "CRIT", &ld.classes);
    cc.vortex_recast_speed = cp("VortexImpact", "RECAST_SPEED", &ld.classes);
    if cc.ignition_frame_energy_up == 0.0 {
        // Ignition は装備していなくてもクラスとして書き出してある（Ignition.Buff の親）
        return unsupported("Ignition の属性");
    }

    // 因子の倍率（`factor_product`）と、心相晶のノード
    let mut bloodline = 1.0;
    let mut axe_rate = 1.0;
    let (mut strike_capped, mut strike_multiplier) = (1.0, 1.0);
    for &f in &factors {
        let props = match mods_json[f].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
        if let Some(x) = props.fo("BLOODLINE_GAIN_MULTIPLIER") { bloodline *= x; }
        if let Some(x) = props.fo("AXE_SPIRAL_STAMINA_RATE") { axe_rate *= x; }
        if let Some(x) = props.fo("FINAL_STRIKE_CAPPED") { strike_capped *= x; }
        if let Some(x) = props.fo("FINAL_STRIKE_BONUS_MULTIPLIER") { strike_multiplier *= x; }
        if matches!(mods[f].beh, Beh::SixthSenseX4 { .. }) { cc.eruption_bonus_factors.push(f); }
        if mod_infos[f].hooks.iter().any(|h| h == "axe_spiral_stamina_rate") { return unsupported("axe_spiral_stamina_rate"); }
        if mod_infos[f].hooks.iter().any(|h| h == "eruption_stage_bonus") && !matches!(mods[f].beh, Beh::SixthSenseX4 { .. }) {
            return unsupported("eruption_stage_bonus");
        }
    }
    cc.final_strike.2 = strike_capped;
    cc.final_strike.3 = strike_multiplier;
    cc.bloodline_gain = bloodline;
    cc.axe_spiral_stamina_rate = axe_rate;
    let mut regen = 185.0;
    for &f in &factor_modifiers {
        let props = match mods_json[f].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
        if let Some(x) = props.fo("STAMINA_REGEN_BONUS") { regen += x; }
        if matches!(mods[f].beh, Beh::DreamArrowRainCore { .. } | Beh::IllusionCollapseCore) { cc.psychoscope = Some(f); }
        else if mod_infos[f].hooks.iter().any(|h| h == "psychoscope_ready_time") { return unsupported("psychoscope_ready_time"); }
    }
    cc.stamina_regen = regen;

    // 常在効果の数
    let tsp = mods.iter().position(|m| matches!(m.beh, Beh::TwinStrikerPassive)).map(|i| mods_json[i]["props"].as_object().unwrap().clone());
    let cgc = mods.iter().position(|m| matches!(m.beh, Beh::CrimsonGaugeConversion)).map(|i| mods_json[i]["props"].as_object().unwrap().clone());
    let Some(tsp) = tsp else { return unsupported("ジョブの常在効果") };
    // 双炎型は炎舞型（炎舞ゲージへの変換）を持たない
    let cgc = match cgc { Some(c) => c, None if formless => Props::new(), None => return unsupported("ジョブの常在効果") };
    if !cgc.list("EXCLUDED_SKILLS").is_empty() { return unsupported("EXCLUDED_SKILLS"); }
    cc.ts = TsConsts {
        fire_element_atk: tsp.f("FIRE_ELEMENT_ATK"), strength: tsp.f("STRENGTH"), main_stat_rate_bonus: tsp.f("MAIN_STAT_RATE_BONUS"),
        fast_to_attack_speed: tsp.f("FAST_TO_ATTACK_SPEED"), mastery_damage_strength: tsp.f("MASTERY_DAMAGE_STRENGTH"),
        mastery_damage_up: tsp.f("MASTERY_DAMAGE_UP"), soul_boost_strength: tsp.f("SOUL_BOOST_STRENGTH"),
        soul_attack_speed: tsp.f("SOUL_ATTACK_SPEED"), soul_attack_speed_boosted: tsp.f("SOUL_ATTACK_SPEED_BOOSTED"),
        soul_dmg_luck: tsp.f("SOUL_DMG_LUCK"), soul_dmg_crit: tsp.f("SOUL_DMG_CRIT"),
        special_stack_duration: tsp.f("SPECIAL_STACK_DURATION"), special_stack_cap: tsp.f("SPECIAL_STACK_CAP"),
        hp_advantage_damage: tsp.f("HP_ADVANTAGE_DAMAGE"), hp_advantage_soul_boost: tsp.f("HP_ADVANTAGE_SOUL_BOOST"),
        frame_energy_max_bonus: tsp.f("FRAME_ENERGY_MAX_BONUS"), frame_energy_per_soul: tsp.f("FRAME_ENERGY_PER_SOUL"),
        gauge_rate: cgc.fd("RATE", 0.0), boiling_final_dmg: cgc.fd("BOILING_FINAL_DMG", 0.0), boiling_drain: cgc.fd("BOILING_DRAIN", 0.0),
        boiling_tick: cgc.fd("BOILING_TICK", 0.0),
    };
    let spp = ld.classes.find("SpecialHitStack").map(|id| ld.classes.info[&id].props.clone()).ok_or_else(|| Unsupported("SpecialHitStack".into()))?;
    cc.special = SpecialConsts {
        base: spp.f("BASE_DAMAGE_UP"), below: spp.f("ENHANCE_BELOW_HP_RATIO"), min: spp.f("ENHANCE_MIN"),
        max: spp.f("ENHANCE_MAX"), full_at: spp.f("ENHANCE_FULL_AT_HP_RATIO"),
    };
    // 双炎型の数（`formless.rs`）
    if formless {
        let props_of = |i: usize| -> Props { match mods_json[i].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() } };
        let has_hook = |i: usize, h: &str| mod_infos[i].hooks.iter().any(|x| x == h);
        let mut fx = super::formless::FormlessConsts { enabled: true, wrath_chance_mult: 1.0, axe_hit_share: 1.0, ..Default::default() };
        fx.rank_mod = mods.iter().position(|m| matches!(m.beh, Beh::FormlessRank));
        if fx.rank_mod.is_none() { return unsupported("双炎型"); }
        let mut sources: Vec<String> = Vec::new();
        for &i in abilities.iter().chain(factors.iter()) {
            for x in props_of(i).list("ERUPTION_SOURCES") { sources.push(x.as_str().unwrap().to_string()); }
        }
        fx.eruption_sources = sources.iter().map(|n| ld.names.intern(n)).collect();
        let mut flare_first = true;
        for &i in &abilities {
            let p = props_of(i);
            if p.b("ERUPTION_CAN_BE_LUCKY") { fx.eruption_can_be_lucky = true; }
            if p.b("ONI_BI_CAN_BE_LUCKY") { fx.oni_bi_can_be_lucky = true; }
            let x = p.fd("FLARE_BURST_DMG_PER_ONI_BI", 0.0);
            fx.flare_per_oni_bi = if flare_first { 0.0 + x } else { fx.flare_per_oni_bi + x };
            flare_first = false;
            if has_hook(i, "on_burning_gear_finish") { fx.gear_finish_hooks.push(i); }
            if has_hook(i, "on_oni_bi_applied") { fx.oni_applied_hooks.push(i); }
            if has_hook(i, "eruption_luck_bonus") {
                if !matches!(mods[i].beh, Beh::EruptionLuck) { return unsupported("eruption_luck_bonus"); }
                fx.luck_bonus_hooks.push(i);
            }
        }
        for &i in abilities.iter().chain(equipment_modifiers.iter()) {
            if has_hook(i, "on_formless_rank_gain") { fx.rank_gain_hooks.push(i); }
        }
        let mut genmou_first = true;
        for &i in &factors {
            let p = props_of(i);
            if p.b("METEOR_CAN_BE_LUCKY") { fx.meteor_can_be_lucky = true; }
            let g = p.fd("METEOR_GENMOU", 0.0);
            fx.meteor_genmou = if genmou_first { 0.0 + g } else { fx.meteor_genmou + g };
            genmou_first = false;
            if let Some(x) = p.fo("WRATH_AXE_ERUPTION_CHANCE_MULTIPLIER") { fx.wrath_chance_mult *= x; }
            if let Some(x) = p.fo("AXE_SPIRAL_HIT_SHARE") { fx.axe_hit_share *= x; }
        }
        let nm = &mut ld.names;
        fx.n = super::formless::FormlessNames {
            twin_rush: nm.intern("twin_rush"), wrath_axe: nm.intern("wrath_axe"), axe_spiral: nm.intern("axe_spiral"),
            spiral_blow: nm.intern("spiral_blow"), crimson_blow: nm.intern("crimson_blow"), crimson_blow_2: nm.intern("crimson_blow_2"),
            burning_gear: nm.intern("burning_gear"), blazing_swing: nm.intern("blazing_swing"), energy_reflux: nm.intern("energy_reflux"),
        };
        let exact = |ld: &mut Loader, name: &str| -> u32 { match ld.classes.id(name) { Some(id) => id, None => ld.classes.intern(&format!("?{name}")) } };
        fx.rank_buff = exact(&mut ld, "game_data.job_passives.twin_striker_formless.FormlessRankBuff");
        fx.blaze = exact(&mut ld, "game_data.abilities.twin_striker_formless.CrimsonBlowDerive.Blaze");
        fx.combo_stack = exact(&mut ld, "game_data.abilities.twin_striker_formless.FormlessCombo.Stack");
        fx.starfire_stack = exact(&mut ld, "game_data.abilities.twin_striker_formless.Starfire.Stack");
        fx.ending_buff = exact(&mut ld, "game_data.abilities.twin_striker_formless.EndingFlame.Buff");
        fx.genmu2_stack = exact(&mut ld, "game_data.equipment.equipment_series.FormlessGenmuTwoPiece.Stack");
        fx.genmu4_buff = exact(&mut ld, "game_data.equipment.equipment_series.FormlessGenmuFourPiece.Buff");
        fx.s4_two_buff = exact(&mut ld, "game_data.equipment.equipment_series.S4FormlessTwoPiece.Buff");
        for (name, slot) in [("game_data.skills.twin_striker_formless.CrimsonBlow", 0), ("game_data.skills.twin_striker_formless.CrimsonBlowStage2", 1),
                             ("game_data.skills.twin_striker_formless_effects.OniBi", 2), ("game_data.skills.twin_striker_formless_effects.FlareBurst", 3),
                             ("game_data.skills.twin_striker_formless_effects.HellfireMeteorStrike", 4)] {
            let Some(id) = ld.classes.id(name) else { return unsupported(format!("ひな形が無い: {name}")) };
            let Some(info) = ld.classes.info.get(&id).cloned() else { return unsupported(format!("ひな形が無い: {name}")) };
            let props = (*info.props).clone();
            let t = ld.make_skill(&info, &props, false)?;
            cc.templates.insert(id, t);
            match slot { 0 => fx.crimson_blow = id, 1 => fx.crimson_blow_2 = id, 2 => fx.oni_bi = id, 3 => fx.flare_burst = id, _ => fx.meteor = id }
        }
        cc.fx = fx;
    }
    // 味方・戦闘の状況（`hp_wave_uptime`）と、レイド装備の4部位（`on_crimson_boiling` など）
    cc.hp_wave_uptime = 0.0;
    for &a in &indices("allies") {
        let props = match mods_json[a].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
        if props.contains_key("hp_wave_uptime") { cc.hp_wave_uptime = pmax(cc.hp_wave_uptime, props.f("hp_wave_uptime")); }
    }
    for &e in &equipment_modifiers {
        let b = short(&mod_infos[e].behaviour);
        if b == "S4CrimsonFourPiece" {
            let props = match mods_json[e].get("props") { Some(Value::Object(p)) => p.clone(), _ => Props::new() };
            if props.s("TARGET_SKILL") != Some("ignition") || props.s("BUFF_QUALNAME") != Some("Ignition.Buff") {
                return unsupported("S4CrimsonFourPiece");
            }
            cc.s4_four_piece = props.f("SECONDS");
        } else if mod_infos[e].hooks.iter().any(|h| ["on_crimson_boiling", "on_crimson_boiling_end", "on_ignition_use", "on_ignition_buff"].contains(&h.as_str())) {
            return unsupported(format!("on_crimson_boiling: {b}"));
        }
    }
    // 武器改造「〜の効果中」: スキルの名前 → そのスキルのバフの型
    for m in mods.iter_mut() {
        if let Beh::AmpBonus { cond: AmpCond::BuffActive(code), .. } = &mut m.beh {
            if *code >= u32::MAX / 2 {
                let name = u32::MAX - 1 - *code;
                let skill = equipped.iter().copied().find(|&s| skills[s].d.name == name);
                *code = match skill.map(|s| &skills[s].beh) {
                    Some(SBeh::Ignition) => cc.c.ignition_buff,
                    Some(SBeh::BurningGear) => cc.c.gear_buff,
                    Some(SBeh::VortexImpact) => cc.c.vortex_buff,
                    Some(SBeh::Imagine(d)) => d.buff_cls,
                    _ => u32::MAX,
                };
            }
        }
    }
    // ゴブリンキングが付けるバフ
    {
        let refine_vals = |v: &Value| -> Vec<f64> { match v { Value::Array(a) => a.iter().map(vnum).collect(), x => vec![vnum(x)] } };
        let sgk = ld.classes.find("StormGoblinKing").and_then(|id| ld.classes.info.get(&id)).map(|i| refine_vals(&i.props["LUCK_EFFECT"]));
        let gg = ld.classes.find("GoblinGuard").and_then(|id| ld.classes.info.get(&id)).map(|i| refine_vals(&i.props["DEFENSE_DOWN"]));
        for (&id, info) in &ld.classes.info {
            let b = short(&info.behaviour);
            let special = match b { "_StormKingBuff" => 1u8, "_GuardDebuff" => 2u8, "_GoblinBuff" => 0u8, _ => continue };
            let mut effects = Vec::new();
            for row in info.props.list("EFFECTS") {
                let Some(t) = parse_target(row[0].as_str().unwrap()) else { return unsupported("ゴブリンのバフ") };
                effects.push((t, refine_vals(&row[1])));
            }
            let special_values = match special { 1 => sgk.clone().unwrap_or_default(), 2 => gg.clone().unwrap_or_default(), _ => Vec::new() };
            cc.goblin_buffs.insert(id, GoblinBuffInfo { effects, special, special_values });
        }
    }

    // スキルの数（ブレイズスイングの段・クリムゾンインパクトの連撃・ラースアクスの段）
    let mut sc = SkillConsts::default();
    if let Some(&s) = equipped.iter().find(|&&s| matches!(skills[s].beh, SBeh::BlazingSwing)) {
        let p = skills[s].props.clone();
        for (i, st) in p.list("STAGE_TIMINGS").iter().enumerate() {
            let length = vnum(&st[0]);
            let attacks = read_attacks(st[1].as_array().unwrap(), TAG_SWING | ((i as u32) << 8));
            sc.swing_stages.push((length, attacks));
        }
        sc.swing_cancel_min_gap = p.f("CANCEL_MIN_GAP");
        sc.swing_frame_energy = p.f("FRAME_ENERGY");
    } else {
        return unsupported("ブレイズスイング");
    }
    let ci = &cc.templates[&c.crimson_impact];
    sc.combo_attacks = read_attacks(ci.props.list("COMBO_ATTACKS"), TAG_COMBO);
    if let Some(&s) = equipped.iter().find(|&&s| matches!(skills[s].beh, SBeh::WrathAxe { follow: false, .. })) {
        for (i, stage) in skills[s].props.list("STAGE_ATTACKS").iter().enumerate() {
            sc.wrath_stage_attacks.push(read_attacks(stage.as_array().unwrap(), TAG_WRATH | ((i as u32) << 8)));
        }
    }
    cc.sc = sc;

    // 対象
    let target = match v.get("target") {
        Some(t) if !t.is_null() => {
            let rank = t["rank"].as_str().unwrap_or("boss");
            Some(TargetDef {
                max_hp: vnum(&t["max_hp"]),
                invulnerable_ratio: vnum(&t["invulnerable_ratio"]),
                initial_ratio: vnum(&t["initial_ratio"]),
                season_strength: num(&t["season_strength"]),
                past_season: t["past_season"].as_bool().unwrap_or(false),
                count: t["count"].as_u64().unwrap_or(1) as usize,
                mortal: t["mortal"].as_bool().unwrap_or(false),
                judgment_echo_miss_chance: num(&t["judgment_echo_miss_chance"]).unwrap_or(0.0),
                elite: rank == "elite" || rank == "boss",
                boss: rank == "boss",
                decline_seconds: num(&t["decline_seconds"]),
                season_defense: t["season_defense"].as_bool().unwrap_or(true),
                skill_reach: t["skill_reach"].as_array().map_or(Vec::new(), |list| list.iter()
                    .map(|x| (ld.names.intern(x[0].as_str().unwrap()), x[1].as_u64().unwrap() as usize)).collect()),
            })
        }
        _ => None,
    };

    // 影のキャラクター（ひな形と、キャラクターの Modifier の並び）
    let mut shadows = Vec::new();
    if let Some(list) = v.get("shadows").and_then(|x| x.as_array()) {
        for item in list {
            let mut template = WorkingStat::default();
            for (k, x) in item["template"].as_object().unwrap() {
                if let (Some(i), Some(val)) = (WorkingStat::field_index(k), num(x)) { *template.field_mut(i) = val; }
            }
            let order: Vec<usize> = item["modifiers"].as_array().unwrap().iter().map(|x| x.as_u64().unwrap() as usize).collect();
            let pick = |bit: u32| -> Vec<usize> { order.iter().copied().filter(|&i| mods[i].hooks & bit != 0).collect() };
            shadows.push(crate::sim::Shadow { template, raw: pick(H_RAW), final_: pick(H_FINAL), settled: pick(H_SETTLED) });
        }
    }

    let imagine_names: Vec<String> = v["imagines"].as_array().unwrap().iter().map(|x| x.as_str().unwrap().to_string()).collect();

    let mut ancestors = vec![Vec::new(); ld.classes.names.len()];
    for (&id, info) in &ld.classes.info {
        if (id as usize) < ancestors.len() { ancestors[id as usize] = info.mro.clone(); }
    }
    let mut ch = Character {
        job, classes: ld.classes, names: ld.names, working_template, shadows, mods, skills, raw, final_, settled, hit, cast, gain, spend,
        bstart, kill, adjust, equipped, factor_modifiers, factors, abilities, equipment_modifiers,
        resource_names: ld.resource_names, resources, target,
        duration: vnum(&v["duration"]),
        clock_from_first_hit: v["clock_from_first_hit"].as_bool().unwrap_or(true),
        start_formless_rank: v["start_formless_rank"].as_f64().unwrap_or(0.0),
        rotation: Vec::new(), rotation_cycle: Vec::new(), rotation_steps: v["rotation"]["steps"].as_array().map_or(0, |x| x.len()), imagine_names, content: cc, isa: Vec::new(), isa_words: 0, ancestors,
    };
    {
        let n = ch.classes.names.len();
        let w = (n + 63) / 64;
        let mut isa = vec![0u64; ch.ancestors.len() * w];
        for (c, a) in ch.ancestors.iter().enumerate() {
            for &b in a { let b = b as usize; if b < n { isa[c * w + b / 64] |= 1 << (b % 64); } }
        }
        ch.isa = isa;
        ch.isa_words = w;
    }
    let rot = &v["rotation"];
    (ch.rotation, ch.rotation_cycle) = compile_rotation(&mut ch, rot["steps"].as_array().unwrap(), rot["loop_from"].as_u64().unwrap() as usize)?;
    {
        // `base_skill_name`（ラースアクスの続きの段・クリムゾンブロウの2段目）と `rank_skill_name`（クリムゾンブロウ→スパイラルブロウ）
        let names = &ch.names.names;
        let id = |name: &str| names.iter().position(|s| s == name).map(|i| i as u32);
        let (wrath_axe, crimson_blow, spiral_blow) = (id("wrath_axe"), id("crimson_blow"), id("spiral_blow"));
        let base: Vec<u32> = (0..names.len() as u32).map(|i| {
            let s = &names[i as usize];
            if s.starts_with("wrath_axe_") { wrath_axe.unwrap_or(i) } else if s == "crimson_blow_2" { crimson_blow.unwrap_or(i) } else { i }
        }).collect();
        let rank: Vec<u32> = base.iter().map(|&b| if Some(b) == crimson_blow { spiral_blow.unwrap_or(b) } else { b }).collect();
        ch.content.fx.base_name = base;
        ch.content.fx.rank_name = rank;
    }
    Ok(ch)
}

// ---------------------------------------------------------------- ローテーション

/// 通常攻撃キャンセルで中止できるまで待つ上限（`rotation_script.CANCEL_WAIT_LIMIT`）
const CANCEL_WAIT_LIMIT: f64 = 3.0;
const WAIT_UNTIL_LIMIT: f64 = 30.0;
/// 「秒数待つ」の判定の許容（`rotation_script.WAIT_SECONDS_EPSILON`）
const WAIT_SECONDS_EPSILON: f64 = 1e-9;

fn resolve_skill(ch: &mut Character, name: &str) -> Res<usize> {
    let name = match name {
        "@imagine1" => ch.imagine_names.get(0).cloned().ok_or_else(|| Unsupported("@imagine1".into()))?,
        "@imagine2" => ch.imagine_names.get(1).cloned().ok_or_else(|| Unsupported("@imagine2".into()))?,
        n => n.to_string(),
    };
    let id = ch.names.intern(&name);
    ch.equipped_skill(id).ok_or_else(|| Unsupported(format!("装備していないスキル: {name}")))
}

fn effect_classes(ch: &Character, name: &str) -> Res<Vec<u32>> {
    let suffix = match name {
        "cross_rush" => "CrossRushBuff", "lifesteal" => "LifestealBuff", "flame_area" => "FlameAreaZone",
        "raging_flame_edge" => "RagingFlameEdge1Stack", "starfire" => "StarfireStack", "ending_flame" => "EndingFlameBuff",
        "arrow_rain_lingering" => "LingeringBuff", "arrow_rain_gale" => "GaleBuff", "arrow_rain_specialist" => "SpecialistBuff",
        // 双炎型（短い名前が炎舞と同じものがあるので、クラスの名前で引く）
        "formless_combo" | "formless_starfire" | "blaze" | "formless_ending_flame" if ch.content.fx.enabled => {
            let fx = &ch.content.fx;
            return Ok(vec![match name {
                "formless_combo" => fx.combo_stack, "formless_starfire" => fx.starfire_stack,
                "blaze" => fx.blaze, _ => fx.ending_buff,
            }]);
        }
        _ => return unsupported(format!("効果: {name}")),
    };
    Ok(ch.classes.find(suffix).into_iter().collect())
}

fn compile_condition(ch: &mut Character, c: &Value) -> Res<Cond> {
    let parts = c.as_array().ok_or_else(|| Unsupported("条件".into()))?;
    let kind = parts[0].as_str().unwrap();
    let arg = |i: usize| -> &Value { &parts[i] };
    let f = |i: usize| -> f64 { vnum(&parts[i]) };
    let formless = ch.content.fx.enabled;
    Ok(match kind {
        "formless_rank_s" if formless => Cond::FormlessRankS,
        "crimson_blow_ready" if formless => Cond::CrimsonBlowReady,
        "boiling" if !formless => Cond::Boiling,
        "final_strike_ready" if !formless => Cond::FinalStrikeReady,
        "not" => Cond::Not(Box::new(compile_condition(ch, arg(1))?)),
        "and" | "or" => {
            let inner = parts[1..].iter().map(|x| compile_condition(ch, x)).collect::<Res<Vec<_>>>()?;
            if kind == "and" { Cond::And(inner) } else { Cond::Or(inner) }
        }
        "ready" => Cond::Ready(resolve_skill(ch, arg(1).as_str().unwrap())?),
        "active" => Cond::Active(resolve_skill(ch, arg(1).as_str().unwrap())?),
        "imagine_expired" => Cond::ImagineExpired(resolve_skill(ch, arg(1).as_str().unwrap())?),
        "channeling" => {
            // 装備していなくても名前で比べる（"@imagineN" だけ解決）
            let raw = arg(1).as_str().unwrap();
            let name = match raw {
                "@imagine1" | "@imagine2" => { let s = resolve_skill(ch, raw)?; ch.skills[s].d.name }
                n => ch.names.intern(n),
            };
            Cond::Channeling(name)
        }
        "target_pct" => Cond::TargetPct(op_of(arg(1).as_str().unwrap())?, f(2)),
        "psychoscope" => Cond::Psychoscope(op_of(arg(1).as_str().unwrap())?, f(2)),
        "effect" => Cond::Effect(effect_classes(ch, arg(1).as_str().unwrap())?),
        "effect_remaining" => Cond::EffectRemaining(effect_classes(ch, arg(1).as_str().unwrap())?, op_of(arg(2).as_str().unwrap())?, f(3)),
        "effect_stacks" => Cond::EffectStacks(effect_classes(ch, arg(1).as_str().unwrap())?, op_of(arg(2).as_str().unwrap())?, f(3)),
        "resource" | "resource_pct" => {
            let name = arg(1).as_str().unwrap();
            let r = ch.resource_names.iter().position(|x| x == name).ok_or_else(|| Unsupported(format!("リソース {name}")))?;
            let op = op_of(arg(2).as_str().unwrap())?;
            let cond = if kind == "resource" { Cond::Resource(r, op, f(3)) } else { Cond::ResourcePct(r, op, f(3)) };
            // 双炎型はスタミナを回復させてから読む（`scenarios/twin_striker_formless._stamina_aware`）
            if formless && name == "stamina" { Cond::Regen(Box::new(cond)) } else { cond }
        }
        "remaining" | "charges" | "charge_remaining" | "buff" | "uses" => {
            let s = resolve_skill(ch, arg(1).as_str().unwrap())?;
            let op = op_of(arg(2).as_str().unwrap())?;
            match kind {
                "remaining" => Cond::Remaining(s, op, f(3)),
                "charges" => Cond::Charges(s, op, f(3)),
                "charge_remaining" => Cond::ChargeRemaining(s, op, f(3)),
                "buff" => Cond::Buff(s, op, f(3)),
                _ => Cond::Uses(s, op, f(3)),
            }
        }
        _ => return unsupported(format!("条件: {kind}")),
    })
}

/// オートアシストを入れる手順の有効なスキル（`scenarios/formless_auto_assist.AutoAssistToggle`）。空なら切る（None）
fn auto_assist_skills(ch: &mut Character, arg: Option<&Value>) -> Res<Option<AutoAssistSkills>> {
    let names: Vec<&str> = arg.and_then(|v| v.as_array()).map_or(Vec::new(), |a| a.iter().filter_map(|x| x.as_str()).collect());
    if names.is_empty() { return Ok(None); }
    let mut skills: AutoAssistSkills = [None; AUTO_KEYS];
    for name in names {
        // クリムゾンブロウは特殊攻撃と同じボタン（以前は別に書けたので読み飛ばす）
        if name == "crimson_blow" { continue; }
        let key = AUTO_SKILLS.iter().position(|k| *k == name).ok_or_else(|| Unsupported(format!("オートアシストのスキル: {name}")))?;
        let skill_name = match name {
            "@imagine1" => match ch.imagine_names.get(0) { Some(n) => n.clone(), None => continue },
            "@imagine2" => match ch.imagine_names.get(1) { Some(n) => n.clone(), None => continue },
            n => n.to_string(),
        };
        let id = ch.names.intern(&skill_name);
        skills[key] = ch.equipped_skill(id);
        if name == "spiral_blow" { skills[0] = skills[key]; }   // 0 は crimson_blow
    }
    Ok(Some(skills))
}

fn basic_skill(ch: &Character) -> Res<usize> {
    ch.equipped.iter().copied().find(|&s| ch.skills[s].d.stype == SkillType::Basic).ok_or_else(|| Unsupported("通常攻撃".into()))
}

fn compile_step(ch: &mut Character, step: &Value) -> Res<Vec<Action>> {
    let parts = step.as_array().ok_or_else(|| Unsupported("手順".into()))?;
    let kind = parts[0].as_str().unwrap();
    let use_ = |skill: usize, interrupt: bool| Action::SkillUse { skill, interrupt, counted: true, probe: None };
    let formless = ch.content.fx.enabled;
    Ok(match kind {
        "crimson" if !formless => vec![Action::Call(CallKind::Crimson)],
        "wrath_axe" => vec![Action::Call(CallKind::WrathAxe)],
        "final_strike" if !formless => vec![Action::Call(CallKind::FinalStrike)],
        "crimson_blow" if formless => vec![Action::Call(CallKind::CrimsonBlow)],
        "axe_tap" if formless => vec![Action::Call(CallKind::AxeTap)],
        "auto_assist" if formless => vec![Action::AutoAssist(auto_assist_skills(ch, parts.get(1))?)],
        "press" => {
            let s = resolve_skill(ch, parts[1].as_str().unwrap())?;
            vec![
                // 出るまで待って押す。待っても出なければ飛ばす（`rotation_script.press`）
                Action::Guard { cond: Cond::Waitable(s), count: 3, waits_for_idle: false },
                Action::WaitUntil { cond: Cond::ReadyOrHopeless(s), timeout: None, poll: 0.05 },
                Action::Guard { cond: Cond::Waitable(s), count: 1, waits_for_idle: false },
                use_(s, false),
            ]
        }
        "use" => vec![use_(resolve_skill(ch, parts[1].as_str().unwrap())?, false)],
        "wait" => {
            let s = resolve_skill(ch, parts[1].as_str().unwrap())?;
            vec![Action::WaitUntil { cond: Cond::WaitRemaining(s, vnum(&parts[2])), timeout: None, poll: 0.05 }]
        }
        "wait_seconds" => {
            // 何も押さずに秒数だけ待つ（`scenarios/rotation_script.wait_seconds` と同じ形: 1回のイベントで待つ）
            let seconds = vnum(&parts[1]);
            vec![Action::WaitUntil { cond: Cond::Const(false), timeout: Some(seconds - WAIT_SECONDS_EPSILON), poll: seconds }]
        }
        "basic_cancel" => {
            let s = resolve_skill(ch, parts[1].as_str().unwrap())?;
            let gap = if parts.len() > 2 { vnum(&parts[2]) } else { 0.0 };
            let basic = basic_skill(ch)?;
            vec![
                Action::Guard { cond: Cond::Waitable(s), count: 5, waits_for_idle: false },
                Action::WaitUntil { cond: Cond::ReadyOrHopeless(s), timeout: None, poll: 0.05 },
                // 待っても出ない（コスト不足など）なら通常攻撃も押さない（Python の `basic_cancel` と同じ）
                Action::Guard { cond: Cond::Waitable(s), count: 3, waits_for_idle: true },
                use_(basic, false),
                Action::WaitUntil { cond: Cond::CancelReady(s, gap), timeout: Some(CANCEL_WAIT_LIMIT), poll: 0.01 },
                use_(s, true),
            ]
        }
        "imagines" | "imagine" => {
            let names: Vec<String> = if kind == "imagines" { ch.imagine_names.clone() } else { vec![parts[1].as_str().unwrap().to_string()] };
            let mut out = Vec::new();
            for n in names {
                let s = resolve_skill(ch, &n)?;
                out.push(Action::When { cond: Cond::ImagineExpired(s), action: Box::new(use_(s, false)) });
            }
            out
        }
        "if" => {
            let actions = compile_step(ch, &parts[2])?;
            if actions.is_empty() { return Ok(vec![]); }
            let cond = compile_condition(ch, &parts[1])?;
            let mut out = vec![Action::Guard { cond, count: actions.len(), waits_for_idle: actions[0].waits_for_idle() }];
            out.extend(actions);
            out
        }
        "if_steps" => {
            let mut actions = Vec::new();
            for inner in parts[2].as_array().unwrap() {
                if inner[0].as_str() == Some("if_steps") { return unsupported("if_steps の中の if_steps"); }
                actions.extend(compile_step(ch, inner)?);
            }
            if actions.is_empty() { return Ok(vec![]); }
            let cond = compile_condition(ch, &parts[1])?;
            let mut out = vec![Action::Guard { cond, count: actions.len(), waits_for_idle: actions[0].waits_for_idle() }];
            out.extend(actions);
            out
        }
        "wait_until" => vec![Action::WaitUntil { cond: compile_condition(ch, &parts[1])?, timeout: Some(WAIT_UNTIL_LIMIT), poll: 0.05 }],
        _ => return unsupported(format!("手順: {kind}")),
    })
}

/// 押す/即押しの手か（`scenarios/rotation_script.is_probed`。一度も出ない手を数える手）
fn is_probed(step: &Value) -> bool {
    let parts = match step.as_array() { Some(p) => p, None => return false };
    match parts[0].as_str() {
        Some("if") => is_probed(&parts[2]),
        Some(k) => matches!(k, "press" | "use" | "basic_cancel"),
        None => false,
    }
}

/// 手順を組み、押す/即押しの手なら、その手の使用（ガードの中も含めて並びの上のもの）に手の番号を付ける
fn compile_probed(ch: &mut Character, step: &Value, index: usize) -> Res<Vec<Action>> {
    let mut actions = compile_step(ch, step)?;
    if is_probed(step) {
        for action in &mut actions {
            if let Action::SkillUse { probe, .. } = action { *probe = Some(index); }
        }
    }
    Ok(actions)
}

fn compile_rotation(ch: &mut Character, steps: &[Value], loop_from: usize) -> Res<(Vec<Action>, Vec<Action>)> {
    let split = loop_from.min(steps.len());
    let mut opening = Vec::new();
    for (i, s) in steps[..split].iter().enumerate() { opening.extend(compile_probed(ch, s, i)?); }
    let mut cycle = Vec::new();
    for (i, s) in steps[split..].iter().enumerate() { cycle.extend(compile_probed(ch, s, split + i)?); }
    Ok((opening, cycle))
}
