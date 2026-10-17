"""Compatibility initialization entry; formal bindings are explicit imports."""
def install():
    return {'rules':'pipeline.rule_interface','transport':'pipeline.model_pool',
            'guard':'pipeline.common.load_document','runtime_replacements':False}
