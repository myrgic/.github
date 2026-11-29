def allowed(config, action):
    enforce = config.get("enforce", True)
    if not enforce:
        return True
    return action in config.get("allow", [])
