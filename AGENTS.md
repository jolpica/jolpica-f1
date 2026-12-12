## Type checking
- `make lint` runs `ty check --error-on-warning` and must pass.
- Type-hint all new/changed function params and returns; avoid `Any` except at DRF/third-party boundaries.
- No bare `# type: ignore` (not honoured). Fix the cause first; if unavoidable use `# ty: ignore[<rule>]  # <reason>`.
- Don't widen `[tool.ty.src] exclude` or relax `[tool.ty.rules]` to get a pass.
- New API response shapes: pydantic models in `jolpica-schemas`, not DRF serializers or dicts.
