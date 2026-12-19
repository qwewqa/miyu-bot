info = Information
info-desc =
    Rarity: { $rarity }
    Character: { $character }
    Attribute: { $attribute }
    Unit: { $unit }
    Release Date: { $release-date }
    Gacha: { $gacha }
    Limited: { $limited ->
        [0] { no }
       *[1] { yes }
    }

availability-name = { $availability ->
    [Permanent] Permanent
    [Limited] Limited
    [Collab] Collab
    [Birthday] Birthday
    [Welfare] Reward
   *[other] Unknown
}

parameters = Parameters
parameters-desc =
    Total: { $total }
    { $heart-emoji } Heart: { $heart }
    { $technique-emoji } Technique: { $technique }
    { $physical-emoji } Physical: { $physical }

skill = Skill
skill-desc =
    Name: { $name }
    Duration: { $duration }
    Score Up: { $score-up } { $score-up-additional }
    Heal: { $heal }

passive = Passive
passive-desc = { $type ->
    [FeverBonus] { groovy-bonus-desc }
    [FeverSupport] { groovy-support-desc }
    [ScoreUpWithDamage] { life-boost-desc }
    [AutoScoreUp] { auto-support-desc }
    [ManualScoreUp] { manual-support-desc }
    [LifeProtect] { life-protect-desc }
    [TapHealing] { tap-healing-desc }
    [ComboBoost] { combo-boost-desc }
    [SupportableScoreUp] { supportable-score-up-desc }
    [SupportableSkillLonger] { supportable-skill-longer-desc }
    [SupportableSympathy] { supportable-sympathy-desc }
    [SupportableSympathyPlus] { supportable-sympathy-plus-desc }
   *[other] None
}
groovy-bonus-desc =
    Groovy Score Up: { $min-value }-{ $max-value }%
groovy-support-desc =
    Solo Groovy
    Groovy Charge Boost: { $min-value }-{ $max-value }%
life-boost-desc =
    Tension Reduction Up: { $sub-value }%
    Constant Score Up: { $min-value }-{ $max-value }%
auto-support-desc =
    Auto Score Up: { $min-value }-{ $max-value }%
manual-support-desc =
    Manual Score Up: { $min-value }-{ $max-value }%
life-protect-desc =
    Tension Reduction Down: { $sub-value }%
    Constant Score Down: { $min-value }-{ $max-value }%
tap-healing-desc =
    Every { $min-value } ({ $max-value }) Perfects, +{ $extra-value} tension
    When Tension > 1001, Score Up { $sub-value }%
combo-boost-desc =
    Combo Score Up: { $min-value }-{ $max-value }%
    If Combo > { $extra-value}, +{ $sub-value }% Score Up
supportable-score-up-desc =
    Support Available
    Score Up: { $min-value }-{ $max-value }%
    Bonus Value: {$sub-value}%
    Bonus Character: { $bonus-character }
supportable-skill-longer-desc =
    Support Available
    Skill Duration Up: { $min-value }-{ $max-value }%
    Bonus Value: {$sub-value}%
    Bonus Character: { $bonus-character }
supportable-sympathy-desc =
    Support Available at +1
    Sympathy: { $min-value }-{ $max-value }%
    Multiplied by # of cards with Sympathy on team
supportable-sympathy-plus-desc =
    Support Available at +1
    Sympathy+: { $min-value }-{ $max-value }%
    Multiplied by # of cards with Sympathy on team
    Effect increased by # of Sympathy cards owned x { $sub-value }%

card-id = Card Id: { $card-id }

card-search = Card Search
card-animation = Animated art
animation-viewer = Interactive art
birthday-video = Birthday video
animation-unavailable = I can’t attach the animation here. You can view the illustration on the card.
