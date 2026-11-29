def delete_note(db, user, note_id):
    note = db.get(note_id)
    if note is None:
        raise KeyError(note_id)
    if note.owner != user.id:
        raise PermissionError("not your note")
    db.delete(note_id)
