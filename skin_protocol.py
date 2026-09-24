"""Small acknowledgements: never echo texture pixels or the project on save."""
FIELDS=('id','created','updated','item_id','image_set_id','image_ids','effect_id',
        'region_effect_ids','native_model_ids')

def metadata(skin):
    return {k:skin[k] for k in FIELDS if k in skin}

def build_reply(result, project):
    keys=('name','item_id','base_item_id','image_set_id','material_effect_id',
          'material_effect_name','source_package')
    return {**{k:result[k] for k in ('pack','bytes','assets','build_dir','installed')},
            'skins':[{k:s[k] for k in keys if k in s} for s in result['skins']],
            'saved_metadata':[metadata(s) for s in project['skins']]}
