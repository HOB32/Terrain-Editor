"""Register Scott's recovered wearables and supplied Magnum skin for local preview."""
import copy
import hashlib
import json
from pathlib import Path
import re
import runpy
import xml.etree.ElementTree as ET

# Prototype IDs are taken from this build's SkinItemSlotItem.txt. GQ gloves are
# deliberately pending: the user declined substituting leather driving gloves.
WEARABLES = [
    ('Watermelon Helmet', 2827, 'Head_Helmet_Watermelon'),
    ('3D Glasses', 2254, 'Eyes_Glasses_3D'),
    ('Craftable Armour', 3378, 'Armor_Craftable'),
    ('Dinosaur Backpack', 2121, 'Back_Backpack_Dinosaur'),
    ('Hardline V2 Backpack', 2121, 'Back_Backpack_HardlineV2'),
    ('Reaver Shirt', 3250, 'Chest_Shirt_Reaver'),
    ('Hardline V2 Jacket', 3250, 'Chest_Jacket_HardlineV2'),
    ('Night Vision Goggles', 2254, 'Face_Goggles_NightVision'),
    ('GQ Waistcoat', 3250, 'Chest_Vest_GQ'),
    ('Tactical Goggles', 2254, 'Eyes_Glasses_Goggles'),
    ('Neck Warmer', 2870, 'Face_NeckWarmer'),
    ('GQ Flat Cap', 2158, 'Head_FlatCap_GQ'),
    ('Hardline V2 Gloves', 2668, 'Hands_TactGloves_HardlineV2'),
    ('Hardline V2 Helmet', 2827, 'Head_Helmet_HardlineV2'),
    ('GQ Trousers', 2109, 'Legs_Pants_GQ'),
    ('GQ Leather Shoes', 2209, 'Feet_LeatherShoes_GQ'),
    ('Round-eye Futuristic Helmet', 2827, 'Head_Helmet_FuturisticRoundEyes'),
]


def encode_table(header, rows):
    return ('#*' + '^'.join(header) + '\r\n' + '\r\n'.join(
        '^'.join(str(r.get(k, '')) for k in header) for r in rows) + '\r\n').encode('utf8')


def fit_magnum_effect(effect):
    # The supplied meshSize inflates the effect shell by 0.327 m, hiding the
    # handgun and grip inside a bright ball. Keep the custom overlay only
    # 1.5 mm above the base surface so it does not overlap the opaque geometry.
    # Multiscroll already applies maskSelector to the actor's paint mask.
    # A second RGB paint mask in maskTexture multiplies the selected G/B
    # regions by its red channel, suppressing the animated layer entirely.
    values = {'meshSize': '0.001500', 'brightness1': '25.000000',
              'brightness2': '18.000000', 'maskTexture': 'White_Mask.dds',
              'maskScaleOffset': '0.000000 0.000000 0.000000 0.000000',
              'uvScroll': '-0.340000 -0.020000 -0.500000 -0.020000',
              'flowAmount': '0.400000'}
    for name, value in values.items():
        parameter = next((p for p in effect if p.get('name') == name), None)
        if parameter is None:
            raise ValueError('Missing custom effect parameter: ' + name)
        parameter.set('value', value)
    return values


def fit_masked_effect(effect, mask):
    """Confine an animated overlay to one painted region instead of the whole model.

    The devhub effect ships `maskTexture = white_square.dds`, i.e. apply everywhere, and that is
    why enabling it before buried the skin - brightness1 31.89 blew the gold pumpkin white and 4.2
    with a dark gradient left v2 almost black. With a real mask the overlay runs only over the body
    and never touches the teeth, the gums or the UV padding.

    `maskSelector` picks the channel; the effect mask puts the body in RED and everything else
    black. `meshSize` is a surface offset in metres - the package README is explicit about that,
    and the local Magnum uses 0.0015, which sits the shell just above the surface instead of
    inflating a shell around it.
    """
    values = {'meshSize': '0.001500',
              'maskTexture': mask,
              'maskSelector': '1.000000 0.000000 0.000000 0.000000',
              'maskScaleOffset': '0.000000 0.000000 0.000000 0.000000',
              # The devhub effect's own tints are RED (1.000, 0.059, 0.059), authored for a red
              # skin. Over gold that reads as a dark muddy wash - the body went olive while the
              # mouth, which the mask excludes, stayed bright. A sheen has to be the colour of the
              # light, not of a different skin, so the tints are a warm gold-white.
              'tint1': '1.000000 0.870000 0.550000 1.000000',
              'tint2': '1.000000 0.950000 0.820000 1.000000',
              # Well below the 31.89 that blew the mask out, and below the 6.0 that dulled it:
              # this is a moving highlight over the gold, not a layer covering it.
              'brightness1': '2.400000',
              'brightness2': '1.200000',
              'bloomReduction': '8.000000',
              'flowAmount': '0.180000'}
    for name, value in values.items():
        parameter = next((p for p in effect if p.get('name') == name), None)
        if parameter is None:
            raise ValueError('Missing effect parameter: ' + name)
        parameter.set('value', value)
    return values


def magnum_colours(source, regions):
    # Use the shipped Magnum's pattern-tint material schema, not three stacked
    # emissive effects. These three base colours correspond to paint-mask RGB.
    parameters = {r['SHADER_PARAMETER_DATA']['SEMANTIC']: copy.deepcopy(r['SHADER_PARAMETER_DATA'])
                  for r in source['SHADER_PARAMETER_DEFINITIONS'] if r['ID'] == 3246}
    if not all('PatternTintBaseColor'+str(i) in parameters for i in range(3)):
        raise ValueError('Missing native Magnum pattern-tint template')
    colors = {r['region']: r['color'] for r in regions}
    for i, region in enumerate('ABC'):
        value = colors.get(region, '')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError('Missing or invalid Magnum region colour: ' + region)
        parameter = parameters['PatternTintBaseColor'+str(i)]
        for n in range(1, 4):
            parameter[f'FLOAT{n}_DEFAULT'] = int(value[n*2-1:n*2+1], 16) / 255
        parameter['FLOAT4_DEFAULT'] = 1
    for name in ('ShowDecalTint','PunchThroughDecal','ShowTilingTint','UseSecondPattern','ShowWearGrunge','UsePaintLayerWear'):
        parameters[name]['BOOLEAN_DEFAULT'] = False
    parameters['ShowPatternTint']['BOOLEAN_DEFAULT'] = True
    for name in ('DecalTint','TilingTint','Pattern0TintMap','Pattern1TintMap'):
        parameters[name]['TEXTURE_DEFAULT'] = 'black.dds'
    return parameters


# How this shader actually colours a garment, read out of the shipped data rather than assumed:
#
#   * The stock pumpkin (group 815) enables NO tint layers. Its diffuse texture averages a neutral
#     (175, 166, 162) and every bit of its orange comes from the BaseTint*A/B ramp. For that family
#     the ramp IS the colour.
#   * The shipped Showdown Gold AR-15 (group 261) is the opposite: its BaseTint stops are all but
#     black (0.000 to 0.067) and it still renders gold, because its colour comes from the
#     ShowDecalTint / ShowTilingTint layers it switches on.
#
# So a ramp is not a multiplier with an identity of 0/0.5/1. Setting the stops to greyscale does
# not pass a texture through - it repaints the model from black to white, which is why the forked
# helmets went dark. A recolour has to move the ramp to the new hue.
#
# It must also not inherit the donor's brightness curve, which is the mistake that followed: that
# curve is authored for the donor's own hue and bottoms out near black, and re-expressing it in a
# luminance-efficient hue like gold pushed every stop dimmer still. See RAMP_SHAPE below for what
# is actually used, and the notes for how each of these was established in game.
# Saturation matters more than the nominal hue here. A tint is scaled down toward the shadow stop,
# and a desaturated warm colour goes olive when you dim it - (1.0, 0.78, 0.33) rendered the mask
# khaki. The stock pumpkin's orange is fully saturated (1.0, 0.47, 0.0), which is why its dark end
# stays a rich brown. This gold keeps most of that saturation so it dims to bronze, not mud.
GOLD = (1.0, 0.66, 0.13)
# Rec. 709 luminance, the usual weighting for this kind of tonal match.
LUMA = (0.2126, 0.7152, 0.0722)


def tint_hue(path=None):
    """The hue forks are recoloured to, overridable for diagnosis.

    `state/skin-diagnostic.json` accepts {"hue": [r, g, b], "flat": true|false,
    "shape": {"Shadow": s, "Midtone": m, "Highlight": h}} and retints every fork in one rebuild.

    "flat" was the test that settled where the colour comes from: forcing all six stops to magenta
    rendered the helmet vivid magenta with its carved detail intact, which proved the ramp reaches
    the model and that the shading comes from the normal map rather than the ramp. It also showed
    the cost of a flat tint - it replaces the diffuse texture's own light and dark, so the teeth
    wash out. Hence a shaped ramp by default, with this file left in place for tuning the hue or
    the depth without touching code.
    """
    path = Path(path) if path else Path(__file__).with_name('state') / 'skin-diagnostic.json'
    try:
        saved = json.loads(path.read_text())
        if saved.get('stock'):
            # The control experiment: forks keep the donor's ramp verbatim, so a fork that still
            # does not match the donor differs somewhere other than colour.
            return None, False, None
        hue = saved.get('hue')
        if (isinstance(hue, list) and len(hue) == 3
                and all(isinstance(c, (int, float)) and 0 <= c <= 1 for c in hue)):
            shape = saved.get('shape')
            if not (isinstance(shape, dict)
                    and all(k in shape and isinstance(shape[k], (int, float)) and 0 <= shape[k] <= 1
                            for k in ('Shadow', 'Midtone', 'Highlight'))):
                shape = None
            return tuple(float(c) for c in hue), bool(saved.get('flat')), shape
    except Exception:
        pass
    return GOLD, False, None


def _luminance(colour):
    return sum(weight * channel for weight, channel in zip(LUMA, colour))


def recolour_ramp(parameters, hue=GOLD):
    """Move a cloned tint ramp to a new hue, keeping each stop's brightness and alpha."""
    reference = _luminance(hue)
    if reference <= 0:
        raise ValueError('Tint hue must have a positive luminance')
    changed = []
    for semantic, parameter in parameters.items():
        if not re.fullmatch(r'BaseTint(Shadow|Midtone|Highlight)[AB]', semantic):
            continue
        original = [parameter[f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)]
        scale = _luminance(original) / reference
        for n, channel in enumerate(hue, 1):
            parameter[f'FLOAT{n}_DEFAULT'] = min(1.0, round(channel * scale, 6))
        changed.append(semantic)
    if len(changed) != 6:
        raise ValueError('Expected six BaseTint ramp parameters, found: ' + ', '.join(changed))
    return parameters


# The decal stamp is switched off on a fork ONLY when the donor's base ramp is what carries its
# colour. The two shipped patterns are:
#
#   * stock pumpkin (group 815) - no layers enabled, all the colour in BaseTint. Its decal, if it
#     had one, would be artwork painted over the fork's own texture, so it can go.
#   * stock ape (group 782) and the Showdown Gold AR-15 (group 261) - BaseTint stops are black and
#     the colour comes entirely from ShowDecalTint / ShowTilingTint. Switching those off leaves
#     nothing at all, which is a black helmet.
#
# So the rule is: never remove a donor's only source of colour. If its ramp is black, the layers
# stay; that is the difference between a gold ape and a silhouette.
DECAL_LAYERS = ('ShowDecalTint', 'PunchThroughDecal')


# What separates the two patterns is SATURATION, not brightness. Measured in the shipped groups:
#
#   stock pumpkin 815   0.826, 0.390, 0.000   saturation 0.83  - strongly hued, the ramp is the colour
#   stock ape     782   0.136, 0.121, 0.163   saturation 0.04  - near-grey, only tonal shading
#   Showdown gold 261   0.067, 0.067, 0.067   saturation 0.00  - pure grey, colour is in the layers
#
# A grey ramp is shading and must be left alone; recolouring it would tint the whole model gold and
# switching its layers off would leave a silhouette. Total brightness does not separate these - the
# ape's ramp sums to 0.59, which is far from black.
SATURATED = 0.1


def ramp_carries_colour(parameters):
    for name in parameters:
        if not re.fullmatch(r'BaseTint(Shadow|Midtone|Highlight)[AB]', name):
            continue
        channels = [parameters[name][f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)]
        if max(channels) - min(channels) > SATURATED:
            return True
    return False


def flatten_ramp(parameters, hue):
    """Every BaseTint stop set to one colour - the diagnostic, not a normal build."""
    for semantic, parameter in parameters.items():
        if re.fullmatch(r'BaseTint(Shadow|Midtone|Highlight)[AB]', semantic):
            for n, channel in enumerate(hue, 1):
                parameter[f'FLOAT{n}_DEFAULT'] = channel
    return parameters


# Shadow, midtone and highlight as fractions of the target hue.
#
# The tint REPLACES the diffuse texture's own light and dark variation, which is where the teeth
# and the carved edges live - a flat tint renders gold but smooth, with the definition washed out.
# So the ramp has to carry that contrast itself.
#
# What it must NOT do is inherit the donor's brightness curve. That is what rendered black: the
# stock pumpkin's ramp is built for orange and bottoms out near zero (0.135, 0.059, 0.000), and
# matching it in a luminance-efficient hue like gold pushes every stop dimmer still. Anchoring the
# highlight at the full hue instead keeps the peak exactly as bright as the flat version that is
# known to render, and the shadow stays a dark gold rather than approaching black.
# The mask reads heavily toward the shadow end - a 0.30 floor pulled the whole helmet dark - so the
# floor sits high enough that the model stays bright while the stops still differ enough to show
# the carving.
RAMP_SHAPE = {'Shadow': 0.38, 'Midtone': 0.70, 'Highlight': 1.0}

# A skin has TWO base ramps and they are not interchangeable. Normalising the stock pumpkin's
# highlights to their own hue shows what each one is for:
#
#     ramp A   (1.000, 0.472, 0.000)   saturation 1.00   the pumpkin body
#     ramp B   (1.000, 0.843, 0.600)   saturation 0.40   the pale carved teeth
#
# That reading was WRONG, and the game said so. Leaving B at the donor's values rendered the mask
# dark maroon - B's shadow stop is (0.140, 0.055, 0.061) and it dominates the visible surface, so
# ramp B is the body, not the teeth. Recolouring BOTH is the only configuration that has ever
# produced a good golden pumpkin in game, confirmed on screen.
#
# Keep this the way it is. Two tint regions are evidently not enough to separate the teeth on this
# model; that needs a painted paint mask and the PatternTint route, not another guess at the ramps.
RECOLOUR_CHANNELS = ('A', 'B')


def donor_falloff(parameters, channel):
    """The donor's own tonal falloff for one ramp, normalised so its brightest stop is 1.0.

    This is the shape the artist authored - where the deep recesses sit relative to the lit
    surface - and it is what makes the carving read. The stock pumpkin's is roughly 0.16 / 0.48 /
    1.0, a far deeper falloff than anything picked by hand: its shadow stop is 0.135 where a
    hand-chosen 0.38 left the mask smooth and waxy, because the gaps between the teeth never went
    dark. Normalising to the top means the model stays as bright as the flat version that renders,
    while the darks come back.
    """
    stops = {}
    for level in ('Shadow', 'Midtone', 'Highlight'):
        parameter = parameters.get(f'BaseTint{level}{channel}')
        if parameter is None:
            return None
        stops[level] = _luminance([parameter[f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)])
    peak = max(stops.values())
    if peak <= 0:
        return None
    return {level: value / peak for level, value in stops.items()}


def shade_ramp(parameters, hue, shape=None, channels=RECOLOUR_CHANNELS):
    """A ramp in the target hue, following the donor's falloff unless one is given.

    Only the channels named are recoloured; the rest keep the donor's own colours, which is how
    the pale teeth survive a gold body.
    """
    changed = []
    for channel in channels:
        falloff = shape or donor_falloff(parameters, channel) or RAMP_SHAPE
        for level, scale in falloff.items():
            semantic = f'BaseTint{level}{channel}'
            parameter = parameters.get(semantic)
            if parameter is None:
                continue
            for n, value in enumerate(hue, 1):
                parameter[f'FLOAT{n}_DEFAULT'] = round(min(1.0, value * scale), 6)
            changed.append(semantic)
    if len(changed) != 3 * len(channels):
        raise ValueError('Expected three stops per recoloured ramp, found: ' + ', '.join(changed))
    return parameters


# The PatternTint route, which is how the shipped skins that need more than one colour do it.
#
# The base tint cannot separate regions - two ramps read as one surface on this model, and setting
# them differently just repainted the body. PatternTint can, because it takes a paint mask naming
# each texel's region and one colour per region. `Weapons_Magnum_PM.dds` shows the convention:
# pure single channels, 52% green / 30% blue / 10% red / 8% black, with no blended texels at all.
#
# Region order follows the mask channels, which is what magnum_colours already documents:
# PatternTintBaseColor0 is red, 1 is green, 2 is blue.
#
# BaseTint is BYPASSED on pattern-tinted texels. Proved in game: with ShowPatternTint on, changing
# BaseTint from the Magnum's flat (0.018 / 0.5 / 0.5) to a full greyscale ramp
# (0.156 / 0.609 / 1.000) produced no visible change at all. The two layers do not combine - a
# masked texel takes its pattern colour flat, and that is why the whole mask went cartoon-like.
#
# So each layer is given the part of the model it is good at, using the mask's fourth state:
#
#     black   no region  -> BaseTint shades it with the full gold ramp, carving intact
#     green   gums       -> PatternTintBaseColor1, flat red
#     blue    teeth      -> PatternTintBaseColor2, flat white
#
# The body is 85% of the model and is the part that needs shading; the teeth and gums are small
# features where flat colour reads perfectly well. BaseTint therefore keeps its recoloured gold
# ramp rather than being neutralised.
PATTERN_KEEPS_BASE_TINT = True
PATTERN_OFF = ('ShowDecalTint', 'PunchThroughDecal', 'ShowTilingTint', 'UseSecondPattern',
               'ShowWearGrunge', 'UsePaintLayerWear')
PATTERN_BLACK = ('DecalTint', 'TilingTint', 'Pattern0TintMap', 'Pattern1TintMap')


def pattern_tint_group(donor_parameters, mask, regions):
    """The donor's material, coloured per region from a painted paint mask."""
    parameters = {parameter['SEMANTIC']: dict(parameter) for parameter in donor_parameters}
    missing = [name for name in ('PatternTintMask', 'ShowPatternTint') +
               tuple(f'PatternTintBaseColor{n}' for n in range(3)) if name not in parameters]
    if missing:
        raise ValueError('Donor group has no pattern tint: ' + ', '.join(missing))
    for index, region in enumerate('ABC'):
        value = regions.get(region, '')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError('Missing or invalid region colour: ' + region)
        parameter = parameters[f'PatternTintBaseColor{index}']
        for n in range(1, 4):
            parameter[f'FLOAT{n}_DEFAULT'] = int(value[n * 2 - 1:n * 2 + 1], 16) / 255
        parameter['FLOAT4_DEFAULT'] = 1
    parameters['PatternTintMask']['TEXTURE_DEFAULT'] = mask
    parameters['ShowPatternTint']['BOOLEAN_DEFAULT'] = True
    for name in PATTERN_OFF:
        if name in parameters:
            parameters[name]['BOOLEAN_DEFAULT'] = False
    for name in PATTERN_BLACK:
        if name in parameters:
            parameters[name]['TEXTURE_DEFAULT'] = 'black.dds'
    return parameters


def fork_group(donor_parameters, hue=None, ramped=False):
    """The donor's material, recoloured, with its decal dropped only when it is safe to.

    The ramp is FLAT by default, and that is an empirical result rather than a preference. A
    luminance-matched gradient - stops scaled to the donor's own brightness curve - rendered the
    helmet black, while a flat bright colour renders vividly with every bit of carved detail
    intact. The model reads the dark end of the ramp, and the donor's shadow stop is nearly black
    (0.135, 0.059, 0.000), so any gradient built from it collapses. The shading does not come from
    the ramp anyway: the normal map and the diffuse texture supply it, which is exactly what the
    flat-colour test showed.
    """
    parameters = {parameter['SEMANTIC']: dict(parameter) for parameter in donor_parameters}
    chosen, flat, shape = tint_hue() if hue is None else (hue, False, None)
    if chosen is None:
        # The control: the donor's material copied verbatim. If the fork still does not look like
        # the donor with identical assets and an identical ramp, the difference is in the fork
        # itself and no amount of colour tuning will find it.
        return parameters
    if ramp_carries_colour(parameters):
        for name in DECAL_LAYERS:
            if name in parameters:
                parameters[name]['BOOLEAN_DEFAULT'] = False
        if flat:
            return flatten_ramp(parameters, chosen)
        return recolour_ramp(parameters, chosen) if ramped else shade_ramp(parameters, chosen, shape)
    # The donor's colour lives in its layers; leave them on and leave the black ramp alone, or the
    # fork renders as a silhouette.
    return parameters


def baked_diffuse_group(donor_parameters):
    """An authored colour atlas already contains its paint; do not stamp donor decals over it."""
    parameters = {p['SEMANTIC']: dict(p) for p in donor_parameters}
    for semantic, parameter in parameters.items():
        if (semantic.startswith('Show') and ('Tint' in semantic or 'Decal' in semantic)) or semantic == 'PunchThroughDecal':
            parameter['BOOLEAN_DEFAULT'] = False
        match = re.fullmatch(r'BaseTint(Shadow|Midtone|Highlight)[AB]', semantic)
        if match:
            value = {'Shadow': 0.0, 'Midtone': 0.5, 'Highlight': 1.0}[match[1]]
            for channel in (1, 2, 3):
                parameter[f'FLOAT{channel}_DEFAULT'] = value
    return parameters


def register(asset, exists, table, items, custom_root=None, appearance_source=None):
    replacements, labels, report = {}, {}, []
    header = table(asset('ClientItemDefinitions.txt'))[0]
    by_id = {int(r['ID']): r for r in items}
    model_header, _, models = table(asset('Models.txt'))
    conversion_header, _, conversions = table(asset('AcctItemConversions.txt'))
    mapping_header, _, mappings = table(asset('AcctItemConversionGroupMappings.txt'))
    input_header, _, inputs = table(asset('AcctItemConversionInputItems.txt'))
    input_groups = {}
    for row in inputs:
        input_groups.setdefault(int(row['INPUT_ITEM_ID']), set()).add(int(row['CONVERSION_GROUP_ID']))
    mapping_ids = {int(row['ID']) for row in mappings}
    input_ids = {int(row['ID']) for row in inputs}
    registry_header, _, registry = table(asset('ClientSteamItems.txt'))
    registry_ids = {int(r['ID']) for r in registry}
    source_header, _, sources = table(asset('ItemSourceLookup.txt'))
    source_ids = {int(r['ITEM_ID']) for r in sources}
    labels[940000] = 'Available in the local customization preview.'
    # replace_items: stock items whose own appearance records give way to ours (a fixed skin).
    additions = {'records': [], 'groups': {40000: {}}, 'replace_items': set()}
    fixes = []
    model_ids = {int(r['ID']) for r in models}
    conversion_ids = {int(r['ID']) for r in conversions}
    registered = {r['MODEL_FILE_NAME'].lower(): int(r['ID']) for r in models}

    def available(name):
        return name in replacements or exists(name)

    def content(name):
        return replacements[name] if name in replacements else asset(name)

    def rig(model):
        root = ET.fromstring(content(model))
        missing = []
        for e in root.iter():
            for key, value in e.attrib.items():
                if key not in ('fileName', 'paletteName', 'sharedTextureAliases', 'textureName') or not value:
                    continue
                if not value.lower().endswith(('.dme', '.dma', '.mrn', '.amr', '.dds')):
                    continue
                alternatives = [value]
                if value.lower().endswith('.mrn'):
                    alternatives.append(value[:-4] + 'x64.mrn')
                if not any(available(v) for v in alternatives):
                    missing.append(value)
        usage = root.find('Usage')
        if missing:
            raise ValueError(f'{model}: missing dependencies {missing}')
        if 'Survivor' in model and (usage is None or usage.get('borrowSkeleton') != '1'):
            raise ValueError('Wearable is not attached to the survivor skeleton: ' + model)
        return {'model': model, 'mesh': root.find('Base').get('fileName'),
                'usage': usage.attrib if usage is not None else {}}

    def add(name, prototype, model, reward_id, recipe_id, number, image_set=None, effect=0, shader_group=40000, rarity=0, local_suffix=True, description=None):
        if reward_id in by_id or recipe_id in by_id:
            raise ValueError('Custom item ID collision')
        base = by_id[prototype]
        name_id = 900000 + reward_id
        label = name + (' [Local]' if local_suffix else '')
        labels[name_id] = label
        reward = dict(base, ID=str(reward_id), NAME_ID=str(name_id), MODEL_NAME=model,
                      SHADER_PARAMETER_GROUP_ID='0', TEXTURE_ALIAS='', OVERLAY_TEXTURE='',
                      OVERRIDE_APPEARANCE='', CONTENT_ID='0', STEAM_ITEM_ID='0', NO_TRADE='1',
                      RARITY='0', DISPLAY_REQUIREMENT='0', FORCE_DISABLE_PREVIEW='0')
        recipe = dict(by_id[3704], ID=str(recipe_id), NAME_ID=str(name_id),
                      IMAGE_SET_ID=reward['IMAGE_SET_ID'], CONTENT_ID='0', STEAM_ITEM_ID=str(recipe_id),
                      NO_TRADE='1', FLAG_CAN_EQUIP='1', DESCRIPTION_ID='940000', RARITY=str(rarity))
        if image_set is not None:
            reward['IMAGE_SET_ID'] = recipe['IMAGE_SET_ID'] = str(image_set)
        # The line under the name in the menu. It is both the recipe's description and its
        # item-source text, so each skin can say where it came from.
        description_id = 940000
        if description:
            description_id = 910000 + reward_id
            labels[description_id] = description
            reward['DESCRIPTION_ID'] = recipe['DESCRIPTION_ID'] = str(description_id)
        items.extend([reward, recipe]); by_id.update({reward_id: reward, recipe_id: recipe})
        # Register only in this isolated client's local catalogue.
        if recipe_id in registry_ids:
            raise ValueError('Local cosmetic registry ID collision')
        registry_ids.add(recipe_id)
        registry.append({'ID': str(recipe_id), 'TRADABLE': '0'})
        if recipe_id in source_ids:
            raise ValueError('Item source ID collision')
        source_ids.add(recipe_id)
        sources.append({'ITEM_ID': str(recipe_id), 'SOURCE_IMAGE_SET_ID': '1655', 'SOURCE_DESCRIPTION_ID': str(description_id)})
        cid = 30000 + number
        if cid in conversion_ids:
            raise ValueError('Conversion ID collision')
        conversion_ids.add(cid)
        conversions.append(dict(ID=str(cid), ACCOUNT_ITEM_ID=str(recipe_id), REWARD_SET_ID='0',
            REWARD_ITEM_ID=str(reward_id), REWARD_ITEM_TINT_ID='0', REWARD_ITEM_COUNT='1',
            REWARD_ITEM_MATERIAL_EFFECT_ID=str(effect), CONTENT_ID='0'))
        # The native category builder (14284a6d0 -> 142848d90) indexes
        # conversions by their input-group members, not by item class/slots.
        groups = input_groups.get(prototype, set())
        if len(groups) != 1:
            raise ValueError(f'Expected one conversion input group for prototype {prototype}')
        group = next(iter(groups))
        if cid in mapping_ids or cid in input_ids:
            raise ValueError('Conversion group mapping ID collision')
        mapping_ids.add(cid); input_ids.add(cid)
        mappings.append({'ID': str(cid), 'CONVERSION_ID': str(cid), 'INPUT_GROUP_ID': str(group)})
        inputs.append({'ID': str(cid), 'CONVERSION_GROUP_ID': str(group), 'INPUT_ITEM_ID': str(reward_id)})
        fits = dress(reward_id, model, number, shader_group, name)
        report.append({'name': label, 'reward': reward_id, 'recipe': recipe_id,
                       'prototype': prototype, 'model': model, 'fits': fits,
                       'materialEffect': effect, 'imageSet': int(recipe['IMAGE_SET_ID'])})

    fixed = set()

    def fix(target, prototype, model, number, shader_group, effect, label):
        """Re-texture an EXISTING menu skin instead of adding a new one.

        The item keeps its id, name, rarity, class, weapon values, recipe, conversion and menu
        category, so it is still the same skin and every saved outfit that chose it still points at
        it. The look is ours: the actor (a fork carries the new textures), the appearance records
        (our shader group replaces the stock ones for this item), the conversion's material effect,
        and - set by the caller - its icon and kill-feed icon."""
        row = by_id.get(target)
        if row is None:
            raise ValueError(f'{label}: skin item {target} to fix is not in this client')
        converting = [c for c in conversions if int(c['REWARD_ITEM_ID']) == target]
        if not converting:
            raise ValueError(f'{label}: item {target} is not a skin in the customise menu, so there is nothing to fix')
        conversion_ids_of = {int(c['ID']) for c in converting}
        categories = {int(m['INPUT_GROUP_ID']) for m in mappings if int(m['CONVERSION_ID']) in conversion_ids_of}
        if not input_groups.get(prototype, set()) & categories:
            raise ValueError(f'{label}: item {target} is a skin of a different item than {prototype}')
        if target in fixed:
            raise ValueError(f'Two library skins fix the same item {target}')
        fixed.add(target)
        row['MODEL_NAME'] = model
        # The skin's animation plays over the new look. A fix that brings no animation of its own
        # keeps the stock skin's (Rainbow Unicorn's rainbow, Toxic's glow): writing 0 here is what
        # left the fixed skins still and lifeless in game.
        if effect:
            for conversion in converting:
                conversion['REWARD_ITEM_MATERIAL_EFFECT_ID'] = str(effect)
        additions['replace_items'].add(target)
        return dress(target, model, number, shader_group, label)

    def dress(item_id, model, number, shader_group, name):
        """Models.txt rows for the actor and one appearance record per gender for the item."""
        fits = []
        for gender, code in ([('Male', 1), ('Female', 2)] if '<gender>' in model else [('', 0)]):
            concrete = model.replace('<gender>', gender)
            fits.append(rig(concrete))
            mid = registered.get(concrete.lower())
            if mid is None:
                mid = 30000 + number * 2 + (code == 2)
                if mid in model_ids:
                    raise ValueError('Model ID collision')
                model_ids.add(mid); registered[concrete.lower()] = mid
                # Inherit only neutral defaults, then identify the actual model.
                row = {k: '0' for k in model_header}
                row.update(ID=str(mid), MODEL_FILE_NAME=concrete, SCALE='1', GENDER=str(code),
                           DESCRIPTION=name, DESCRIPTOR='', MATERIAL_TYPE='', **{'': ''})
                models.append(row)
            aid = 40000 + number * 2 + (code == 2)
            additions['records'].append({'ID': aid, 'ITEM_APPEARANCE_DATA': {
                'ID': aid, 'ITEM_ID': item_id, 'MODEL_ID': mid, 'GENDER_ID': code,
                'SHADER_PARAMETER_GROUP_ID': shader_group}})
        return fits

    for n, (name, prototype, stem) in enumerate(WEARABLES):
        model = 'Survivor<gender>_' + stem + '.adr'
        if stem == 'Chest_Shirt_Reaver':
            for gender in ('Male', 'Female'):
                original = model.replace('<gender>', gender)
                root = ET.fromstring(asset(original))
                root.find('Usage').set('actorUsage', '2')
                root.find('Usage').set('borrowSkeleton', '1')
                replacements['Local_' + original] = ET.tostring(root, encoding='utf8')
            model = 'Local_' + model
        # Watermelon uses its existing verified appearance colours; other
        # recovered actors retain their authored DMA and texture aliases.
        add(name, prototype, model, 20100+n*2, 20101+n*2,
            n, shader_group=2718 if n == 0 else 40000)

    # Custom skins come from the permanent library (custom-skins1315.py), never straight from a
    # devhub build: a build ships whole stock-based tables and renumbers from 20000 every time.
    provenance, old_meshes, skipped_stock, world_effects = None, [], [], []
    library = runpy.run_path(str(Path(__file__).with_name('custom-skins1315.py')))
    legacy_actors = runpy.run_path(str(Path(__file__).with_name('legacy-actors1315.py')))
    if custom_root:
        library['import_build'](custom_root)
    custom_skins = library['skins']()
    if custom_skins:
        if appearance_source is None:
            raise ValueError('Custom skins require the native appearance template')
        template = json.loads(Path(appearance_source).read_text())
        # Which shader parameter group each stock item/model already uses. A forked skin keeps its
        # donor's group: group 40000 is EMPTY, and a material with no parameters renders pitch
        # black, which is what the forked helmets were doing - the animated overlay was the only
        # thing visible over them (bright white at brightness1 31.89, near black at 4.2).
        stock_group_by_item, stock_group_by_model = {}, {}
        for record in template['ITEM_APPEARANCE_DEFINITIONS']:
            appearance = record['ITEM_APPEARANCE_DATA']
            stock_group_by_item.setdefault(appearance.get('ITEM_ID'), appearance.get('SHADER_PARAMETER_GROUP_ID'))
            stock_group_by_model.setdefault(appearance.get('MODEL_ID'), appearance.get('SHADER_PARAMETER_GROUP_ID'))

        # A group only counts if it actually carries parameters; an empty one renders the item black.
        group_parameters = {}
        for record in template['SHADER_PARAMETER_DEFINITIONS']:
            group_parameters.setdefault(record['ID'], []).append(record['SHADER_PARAMETER_DATA'])
        populated = set(group_parameters)

        def donor_group(donor_actor, prototype_id):
            candidates = [stock_group_by_item.get(prototype_id)]
            candidates += [stock_group_by_model.get(registered.get(donor_actor.replace('<gender>', gender).lower()))
                           for gender in ('Male', 'Female')]
            for group in candidates:
                if group in populated:
                    return group
            raise ValueError('No populated stock shader group to inherit for ' + donor_actor)
        image_tables = {name: table(asset(name)) for name, _ in library['IMAGE_TABLES']}
        used = {name: {int(r[key]) for r in image_tables[name][2]} for name, key in library['IMAGE_TABLES']}
        xml_name = library['XML_NAME']
        root = ET.fromstring(asset(xml_name))
        effect_ids = {int(e.get('id')) for e in root if e.get('id')}
        canonical = {r['MODEL_FILE_NAME'].lower(): r['MODEL_FILE_NAME'] for r in models}
        provenance = []
        def prototype_guess(entry):
            return library['prototype_for'](entry, by_id, input_groups)[0]

        for skin in custom_skins:
            ids, record, entry = skin['ids'], skin['record'], skin['record']['entry']
            # Icons. A fix brings its own icon too: the fixed skin keeps its name and menu slot, but
            # customisation, the inventory and the kill feed show the new artwork.
            target = ids.get('fixes')
            for name, data in ((f.name, f.read_bytes()) for f in sorted((skin['folder']/'files').iterdir())):
                if name in replacements or exists(name) and asset(name) != data:
                    raise ValueError('Custom icon name collision: ' + name)
                replacements[name] = data
            # Image rows move into the skin's own id block.
            if ids['imageSet'] in used['ImageSets.txt'] or ids['imageSet'] in used['ImageSetMappings.txt']:
                raise ValueError('Custom image set ID collision')
            used['ImageSets.txt'].add(ids['imageSet']); used['ImageSetMappings.txt'].add(ids['imageSet'])
            image_tables['ImageSets.txt'][2].append(dict(record['imageSet'], ID=str(ids['imageSet'])))
            for row in record['images']:
                new = skin['imageMap'][int(row['ID'])]
                if new in used['Images.txt']:
                    raise ValueError('Custom image ID collision')
                used['Images.txt'].add(new)
                image_tables['Images.txt'][2].append(dict(row, ID=str(new)))
            for row in record['mappings']:
                image_tables['ImageSetMappings.txt'][2].append(dict(row, IMAGE_SET_ID=str(ids['imageSet']),
                    IMAGE_ID=str(skin['imageMap'][int(row['IMAGE_ID'])])))
            # Kill-feed icon (record['killfeed'] = {'file': ...}, the file sits in files/): a HUD image
            # set of its own, the way the hub's pack2 build does it. Set 35000 + number and the next
            # free image id in the skin's block keep both inside ids the skin already owns.
            hud_set = None
            killfeed = (record.get('killfeed') or {}).get('file')
            if killfeed:
                if not (skin['folder'] / 'files' / killfeed).is_file():
                    raise ValueError(f"{skin['key']}: kill-feed icon {killfeed} is missing from files/")
                if len(record['images']) >= 8:
                    raise ValueError(f"{skin['key']}: no free image id left for the kill-feed icon")
                hud_set, hud_image = 35000 + ids['number'], ids['imageBase'] + len(record['images'])
                if hud_set in used['ImageSets.txt'] or hud_image in used['Images.txt']:
                    raise ValueError('Custom kill-feed image ID collision')
                used['ImageSets.txt'].add(hud_set); used['ImageSetMappings.txt'].add(hud_set); used['Images.txt'].add(hud_image)
                image_row = dict(record['images'][0]) if record['images'] else {'CONTENT_ID': '0', '': ''}
                image_tables['Images.txt'][2].append(dict(image_row, ID=str(hud_image), FILE_NAME=killfeed))
                image_tables['ImageSets.txt'][2].append(dict(record['imageSet'], ID=str(hud_set),
                    DESCRIPTION='Custom.' + skin['key'] + '.KillFeed'))
                mapping_row = dict(record['mappings'][0]) if record['mappings'] else {'': ''}
                for image_type in ('4', '5', '6', '7'):
                    image_tables['ImageSetMappings.txt'][2].append(dict(mapping_row, IMAGE_SET_ID=str(hud_set),
                        **{'*IMAGE_TYPE': image_type}, IMAGE_ID=str(hud_image)))
            adjustments = None
            for effect in skin['effects']:
                new = skin['effectMap'][int(effect.get('id'))]
                if new in effect_ids:
                    raise ValueError('Material effect ID collision')
                effect_ids.add(new)
                for parameter in effect:
                    # A texture the skin brings with its own model (an overlay's mask or uploaded
                    # pattern) is installed with that model below.
                    if parameter.get('type') == 'texture' and not exists(parameter.get('value', '')) and \
                            parameter.get('value', '') not in (ids.get('model') or {}).get('files', ()):
                        raise ValueError('Missing custom effect texture: ' + parameter.get('value', ''))
                imported = copy.deepcopy(effect)
                imported.set('id', str(new))
                if record.get('fitMagnumEffect') and int(effect.get('id')) == entry['material_effect_id']:
                    adjustments = fit_magnum_effect(imported)
                    if not exists('Weapons_Magnum_PM.dds'):
                        raise ValueError('Missing Magnum material mask')
                elif ids.get('model', {}).get('effectMask') and int(effect.get('id')) == entry['material_effect_id']:
                    adjustments = fit_masked_effect(imported, ids['model']['effectMask'])
                root.append(imported)
            prototype, chosen_by = library['prototype_for'](entry, by_id, input_groups)
            actor = entry['actor'].lower()
            model = library['MODEL_SUBSTITUTE'].get(actor) or canonical.get(actor, entry['actor'])
            model = re.sub(r'^Survivor(Male|Female)_', 'Survivor<gender>_', model, flags=re.I)
            forked = ids.get('model')
            if forked:
                # The skin has its own actors, meshes, palettes and textures with the colours baked
                # in (custom-skin-models1315.py). Pattern tint needs a paint mask the stock actor
                # never had, so the donor's own material setup is inherited instead and nothing
                # fights the baked map.
                folder = library['LIBRARY'] / '_models' / skin['key']
                own_files = {name.lower(): name for name in forked['files']}
                own_mesh = lambda name: (folder / own_files[name.lower()]).read_bytes() if name.lower() in own_files else None
                for name in forked['files']:
                    data = (folder / name).read_bytes()
                    if exists(name):
                        # A skin never replaces a game file: that would change every item using it.
                        # (Skin Maker exports once carried the stock first-person actor with a
                        # derived paint mask; the skin's own actors never reference it.)
                        skipped_stock.append({'key': skin['key'], 'file': name})
                        continue
                    if name in replacements:
                        if replacements[name] == data:
                            continue    # the same file shipped by two skins (a shared derived mask)
                        raise ValueError('Forked model file collides with an existing asset: ' + name)
                    if name.lower().endswith('.adr'):
                        # An old mesh keeps its old rig: a copy of the 2016 AK must not play the
                        # 2018 AK's animation set or leave shader slots unbound (legacy-actors1315.fit_old_mesh).
                        data, fitted = legacy_actors['fit_old_mesh'](data, own_mesh, asset, exists)
                        if fitted:
                            old_meshes.append(dict(fitted, key=skin['key'], actor=name))
                    replacements[name] = data
                model = forked['actor']
                # Merge private particle/composite rows, preserving every stock effect.
                for table_name, snippets in forked.get('effectDefinitions', {}).items():
                    if table_name not in ('ActorFXDefinitions.xml','ActorCompositeEffectDefinitions.xml'):
                        raise ValueError('Unsupported custom effect table: '+table_name)
                    effect_root=ET.fromstring(replacements.get(table_name) or asset(table_name))
                    existing_ids={e.get('id') for e in effect_root}
                    for snippet in snippets:
                        effect_row=ET.fromstring(snippet)
                        if effect_row.get('id') in existing_ids:raise ValueError('Custom particle ID collision: '+effect_row.get('id'))
                        if effect_row.get('definitionName') and not exists(effect_row.get('definitionName')):
                            raise ValueError('Missing custom particle resource: '+effect_row.get('definitionName'))
                        existing_ids.add(effect_row.get('id'));effect_root.append(effect_row)
                    replacements[table_name]=ET.tostring(effect_root,encoding='utf-8',xml_declaration=True)
                # The donor's material setup, with every layer switched off. The ape's only group
                # (782) enables ShowDecalTint and PunchThroughDecal, which stamps KotKSull_01_DT.dds
                # over the mask; a forked skin already carries its colours in its own texture and
                # wants nothing painted on top of them.
                donor = donor_group(forked['forkedFrom'], prototype)
                shader_group = ids['shaderGroup']
                # A fork with a painted paint mask colours per region through PatternTint; without
                # one the base ramps are all there is, and they cannot separate regions on a model.
                mask = forked.get('paintMask')
                if forked.get('shaderParameters'):
                    # A Skin Maker export carries its own finished parameter set (e.g. Toxic: the
                    # stock Toxic AK-47 group with its Electro tiling tint); it is used as it is.
                    additions['groups'][shader_group] = copy.deepcopy(forked['shaderParameters'])
                elif forked.get('materialPolicy') == 'baked-diffuse':
                    additions['groups'][shader_group] = baked_diffuse_group(group_parameters[donor])
                elif mask:
                    # Pattern tint for the masked features, and the gold base ramp underneath for
                    # the unmasked body, which is the only part that needs shading.
                    coloured = fork_group(group_parameters[donor])
                    additions['groups'][shader_group] = pattern_tint_group(
                        list(coloured.values()), mask, entry.get('region_effects', []) and
                        {r['region']: r['color'] for r in entry['region_effects']} or {})
                else:
                    additions['groups'][shader_group] = fork_group(group_parameters[donor])
            elif entry.get('region_effects'):
                shader_group = ids['shaderGroup']
                additions['groups'][shader_group] = magnum_colours(template, entry.get('region_effects', []))
            else:
                # An effect-only skin: the whole look is the animated overlay, so the base paint
                # stays exactly as the stock actor ships it. Inventing a pattern-tint group here
                # would put a flat colour under the effect and fight it for the same surface.
                shader_group = donor_group(entry['actor'], prototype_guess(entry))
                additions['groups'].pop(shader_group, None)
            display = ids.get('display') or {}
            shown = display.get('name') or entry['name']
            # The screen prints the rarity label after the name; a chosen tier wins over the guess.
            rarity = display.get('rarity')
            if rarity is None:
                rarity = 8 if 'ultra rare' in entry['name'].lower() or skin['key'] == library['MAGNUM_KEY'] else 0
            # A forked skin already carries its colours in its own baked texture. The devhub's
            # animated overlay covers the whole model (maskTexture white_square), so it buries that
            # texture: brightness1 31.89 blew the gold pumpkin out to white, 4.2 with a dark gradient
            # left v2 almost black. The game's own Showdown Gold AR-15 (item 2788) ships material
            # effect 0 and does everything through tint layers, so a forked skin does the same.
            # A forked skin only gets its animated overlay once it has a mask to confine it to;
            # unmasked it covers the whole model and buries the skin underneath.
            # No effect id (an animation is optional) means no animation. A Skin Maker overlay
            # (overlayEffect) is drawn over the skin's own look exactly as it was authored.
            effect = (skin['effectMap'].get(entry.get('material_effect_id'), 0)
                      if (not forked or forked.get('effectMask') or forked.get('overlayEffect')) else 0)
            if target:
                fits = fix(int(target), prototype, model, ids['number'], shader_group, effect, shown)
                fixes.append({'key': skin['key'], 'item': int(target), 'model': model, 'fits': fits,
                              'shaderGroup': shader_group, 'materialEffect': effect})
            else:
                add(shown, prototype, model, ids['reward'], ids['recipe'], ids['number'],
                    image_set=ids['imageSet'], effect=effect,
                    rarity=rarity, local_suffix=False, shader_group=shader_group,
                    description=display.get('description'))
            # The animation in the game world. The menu plays a skin's material effect from its
            # conversion (ClientSkinItemManager, front end only); a gameplay zone never does, and
            # the Equipment attachment's effect field draws nothing in BR1315 (tested 2026-09-25).
            # What does play anywhere the model is drawn is the actor's own <EffectList>: a
            # composite effect with one MODELMATERIAL part - the game's own TEST_WeaponFX_Fire (5571)
            # is exactly that, playing weapon skin 1071. So a skin with its own model gets such a
            # composite (id 9800 + index), listed in each of its private actors.
            playing = effect
            if target and not playing:
                playing = next((int(c['REWARD_ITEM_MATERIAL_EFFECT_ID']) for c in conversions
                                if int(c['REWARD_ITEM_ID']) == int(target) and int(c['REWARD_ITEM_MATERIAL_EFFECT_ID'])), 0)
            if forked and playing:
                composite_name = 'CMP_' + skin['key']
                composite_id = 9800 + ids['index']
                table_name = 'ActorCompositeEffectDefinitions.xml'
                composites = ET.fromstring(replacements.get(table_name) or asset(table_name))
                if any(e.get('id') == str(composite_id) for e in composites):
                    raise ValueError(f'{skin["key"]}: composite effect id {composite_id} is taken')
                row = ET.SubElement(composites, 'EffectDefinition', {'name': composite_name, 'id': str(composite_id),
                                                                    'loadType': '0', 'effectCount': '1'})
                part = ET.SubElement(row, 'Effect', {'triggerName': '', 'effectType': 'MODELMATERIAL',
                                                     'effectId': str(playing), 'contextScope': 'ALL'})
                ET.SubElement(part, 'Trigger', {'time': '0.000000', 'eventSlot': '0'})
                replacements[table_name] = ET.tostring(composites, encoding='utf-8', xml_declaration=True)
                listed = f'<Effect toolName="fx" type="compositeEffect" name="{composite_name}" id="{composite_id}" />'
                for name in forked['files']:
                    if not name.lower().endswith('.adr') or name not in replacements:
                        continue
                    text = replacements[name].decode('utf-8')
                    if composite_name in text:
                        continue
                    if '</EffectList>' in text:
                        text = text.replace('</EffectList>', f'    {listed}\n    </EffectList>', 1)
                    elif '<CollisionType' in text:
                        text = text.replace('<CollisionType', f'<EffectList>\n        {listed}\n    </EffectList>\n    <CollisionType', 1)
                    else:
                        text = text.replace('</ActorRuntime>', f'    <EffectList>\n        {listed}\n    </EffectList>\n</ActorRuntime>', 1)
                    replacements[name] = text.encode('utf-8')
                world_effects.append({'key': skin['key'], 'composite': composite_id, 'materialEffect': playing})
            # Point the item at its icons: a fixed skin's weapon row and its recipe rows (what the
            # customise menu and inventory draw) take the new icon set; any weapon row gets the kill feed.
            weapon_row = by_id[int(target) if target else ids['reward']]
            if target and record['images']:
                weapon_row['IMAGE_SET_ID'] = str(ids['imageSet'])
                for conversion in conversions:
                    recipe = by_id.get(int(conversion['ACCOUNT_ITEM_ID']))
                    if int(conversion['REWARD_ITEM_ID']) == int(target) and recipe is not None:
                        recipe['IMAGE_SET_ID'] = str(ids['imageSet'])
            if hud_set is not None and 'HUD_IMAGE_SET_ID' in header:
                weapon_row['HUD_IMAGE_SET_ID'] = str(hud_set)
            provenance.append({'key': skin['key'], 'name': shown, 'description': display.get('description'), 'ids': ids, 'prototype': prototype,
                               'item': int(target) if target else ids['reward'], 'fixes': int(target) if target else None,
                               'prototypeChosenBy': chosen_by, 'model': model, 'ownModel': bool(forked), 'rarity': rarity, 'materialEffect': effect, 'shaderGroup': shader_group, 'source': record['provenance'],
                               'effectAdjustments': adjustments, 'regionEffects': entry.get('region_effects', []),
                               'regionStatus': 'Native pattern-tint group applies the three base colours; the main effect animates the surface.'})
        for name, _ in library['IMAGE_TABLES']:
            replacements[name] = encode_table(image_tables[name][0], image_tables[name][2])
        replacements[xml_name] = ET.tostring(root, encoding='utf8', xml_declaration=True)
    replacements['ClientItemDefinitions.txt'] = encode_table(header, items)
    replacements['Models.txt'] = encode_table(model_header, models)
    replacements['AcctItemConversions.txt'] = encode_table(conversion_header, conversions)
    replacements['AcctItemConversionGroupMappings.txt'] = encode_table(mapping_header, mappings)
    replacements['AcctItemConversionInputItems.txt'] = encode_table(input_header, inputs)
    replacements['ClientSteamItems.txt'] = encode_table(registry_header, registry)
    replacements['ItemSourceLookup.txt'] = encode_table(source_header, sources)
    return replacements, additions, labels, {'items': report, 'fixes': fixes, 'pending': ['GQ Gloves'], 'customSource': provenance, 'oldMeshActors': old_meshes, 'skippedStockFiles': skipped_stock, 'worldEffects': world_effects,
        'repairs': ['Female Reaver actor now borrows its existing 130-bone survivor rig.',
                    'Tactical goggles use Eyes_Glasses_Goggles; the older Face_Goggles_Tactical actor has three unavailable Ivan textures.']}


def stage_locale(client, labels):
    # The native loader requires strictly increasing DATA OFFSETS as well as
    # an ordered hash index (0x141d4c356). Preserve each original record's bytes,
    # including embedded newlines, but rebuild both files in the same order.
    # Jenkins lookup2 of "Global.Text.<id>": the original workspace's z1br-tools, else the dev hub's copy.
    here = Path(__file__).resolve().parent
    tools = [here.parent/'z1br-tools/localization.py', here.parent.parent/'asset_studio/localization.py']
    lookup2 = runpy.run_path(str(next(p for p in tools if p.exists())))['lookup2']
    locale = client/'Locale'
    dat, directory = locale/'en_us_data.dat', locale/'en_us_data.dir'
    def original(path):
        backup = path.with_suffix(path.suffix + '.before-local-wardrobe')
        return backup.read_bytes() if backup.exists() else path.read_bytes()
    raw = original(dat); index = original(directory).decode('utf8')
    existing = {int(line.split(b'\t',1)[0]) for line in raw[3:].splitlines() if line.split(b'\t',1)[0].isdigit()}
    rows = [line for line in index.splitlines() if line and not line.startswith('#')]
    if not raw.endswith(b'\r\n'): raise ValueError('Unexpected locale line endings')
    records = {}
    for row in rows:
        key, offset, length, kind = row.split('\t')
        record = raw[int(offset):int(offset)+int(length)]
        if record.split(b'\t',1)[0] != key.encode():
            raise ValueError('Original locale index does not match data')
        records[int(key)] = (record, kind)
    for key, label in labels.items():
        h = lookup2('Global.Text.' + str(key))
        if h in existing or any(c in label for c in '\r\n\t'): raise ValueError('Locale ID collision or invalid label')
        existing.add(h)
        line = f'{h}\tucdt\t{label}'.encode('utf8')
        records[h] = (line, 'd')
    raw, rows = b'\xef\xbb\xbf', []
    for key, (record, kind) in sorted(records.items()):
        rows.append(f'{key}\t{len(raw)}\t{len(record)}\t{kind}')
        raw += record + b'\r\n'
    headers = [line for line in index.splitlines() if line.startswith('#')]
    headers = [re.sub(r'(?<=Count:\t)\d+', str(len(rows)), line) for line in headers]
    headers = [re.sub(r'(?<=MD5Checksum: )[0-9A-F]+', hashlib.md5(raw).hexdigest().upper(), line) for line in headers]
    result = ('\r\n'.join(headers + sorted(rows, key=lambda r:int(r.split('\t')[0])))+'\r\n').encode()
    for line in rows:
        _, offset, length, _ = line.split('\t'); chunk = raw[int(offset):int(offset)+int(length)]
        if chunk.split(b'\t')[0] != line.split('\t')[0].encode(): raise ValueError('Locale index verification failed')
    offsets = [int(row.split('\t')[1]) for row in rows]
    if any(a >= b for a,b in zip(offsets, offsets[1:])):
        raise ValueError('Locale offsets must increase with index order')
    dat.with_suffix('.dat.tmp').write_bytes(raw)
    directory.with_suffix('.dir.tmp').write_bytes(result)
    return [dat, directory]
