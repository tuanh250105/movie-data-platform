# Delta Lake Time Travel Demo (Pha 1)

Truy vấn cùng bảng `movies_metadata` tại 2 phiên bản snapshot (trước và sau khi MERGE phim mới *Hard Truths* `id=1013154`):

- **Version 0 (`SELECT id, title FROM movies_metadata VERSION AS OF 0`)**: `1` dòng — `[{'id': '155', 'title': 'The Dark Knight'}]`
- **Version 1 (`SELECT id, title FROM movies_metadata VERSION AS OF 1`)**: `2` dòng — `[{'id': '1013154', 'title': 'Hard Truths'}, {'id': '155', 'title': 'The Dark Knight'}]`
