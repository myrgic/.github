def pages(items, size):
    out = []
    for start in range(0, len(items), size):
        out.append(items[start:start + size])
    return out
