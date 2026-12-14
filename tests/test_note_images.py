"""``note_images``: rewriting a draft's local picture references to uploaded links."""

from __future__ import annotations

from pepper_cli import note_images

_U = note_images.Uploaded(filename="chart.svg", artifact_id="abc")


def _rw(body: str, *uploads: note_images.Uploaded) -> note_images.Rewrite:
    return note_images.rewrite(body, list(uploads or (_U,)))


def test_an_obsidian_embed_becomes_a_note_image() -> None:
    assert _rw("See ![[chart.svg]] here.").body == "See ![](/artifacts/abc/raw) here."


def test_an_embed_label_becomes_alt_but_a_size_is_dropped() -> None:
    assert _rw("![[chart.svg|Q3 revenue]]").body == "![Q3 revenue](/artifacts/abc/raw)"
    assert _rw("![[chart.svg|300]]").body == "![](/artifacts/abc/raw)"
    assert _rw("![[chart.svg|300x200]]").body == "![](/artifacts/abc/raw)"


def test_an_embed_matches_by_file_name_in_any_folder_and_case() -> None:
    assert _rw("![[attachments/Chart.SVG]]").replaced == 1


def test_a_markdown_image_keeps_its_alt_and_title() -> None:
    body = '![Revenue](./img/chart.svg "Q3")'
    assert _rw(body).body == '![Revenue](/artifacts/abc/raw "Q3")'


def test_an_angle_bracketed_target_with_spaces_and_an_encoded_one_match() -> None:
    u = note_images.Uploaded(filename="my chart.svg", artifact_id="abc")
    assert _rw("![](<img/my chart.svg>)", u).replaced == 1
    assert _rw("![](img/my%20chart.svg)", u).replaced == 1


def test_urls_site_paths_and_other_files_are_left_alone() -> None:
    body = (
        "![a](https://example.com/chart.svg) ![b](/artifacts/x/raw) "
        "![[other.png]] ![[Meeting notes]] [chart.svg](chart.svg)"
    )
    done = _rw(body)
    assert done.body == body
    assert done.replaced == 0
    assert done.unreferenced == (_U,)


def test_alt_text_from_an_embed_is_escaped() -> None:
    assert _rw("![[chart.svg|a [b c]]").body == "![a \\[b c](/artifacts/abc/raw)"


def test_every_reference_is_rewritten_and_none_left_unreferenced() -> None:
    done = _rw("![[chart.svg]]\n\n![x](chart.svg)")
    assert done.replaced == 2
    assert done.unreferenced == ()


def test_append_unreferenced_puts_each_on_its_own_line() -> None:
    assert note_images.append_unreferenced("Text\n", (_U,)) == "Text\n\n![](/artifacts/abc/raw)\n"
    assert note_images.append_unreferenced("", (_U,)) == "![](/artifacts/abc/raw)\n"
    assert note_images.append_unreferenced("Text", ()) == "Text"


def test_references_inside_code_are_examples_and_left_alone() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    body = "Write `![x](chart.svg)` like so.\n\n```md\n![[chart.svg]]\n```\n"
    done = note_images.rewrite(body, uploads)
    assert done.body == body
    assert done.replaced == 0
    assert done.unreferenced == tuple(uploads)


def test_escaped_alt_and_parenthesised_target_are_matched() -> None:
    uploads = [note_images.Uploaded("chart(1).svg", "abc")]
    done = note_images.rewrite("![a\\]b](img/chart(1).svg)", uploads)
    assert done.body == "![a\\]b](/artifacts/abc/raw)"


def test_a_stray_backtick_does_not_hide_a_later_paragraph() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    body = "Use a lone ` here.\n\n![[chart.svg|Revenue]]\n\nSee `x`.\n"
    done = note_images.rewrite(body, uploads)
    assert done.replaced == 1
    assert "/artifacts/abc/raw" in done.body
    assert "![[chart.svg" not in done.body


def test_escaped_picture_syntax_is_text_and_left_alone() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    body = "Write \\![x](chart.svg) or \\![[chart.svg]] to show it.\n"
    done = note_images.rewrite(body, uploads)
    assert done.body.startswith(body)
    assert done.replaced == 0
    assert done.unreferenced == tuple(uploads)


def test_an_escaped_backslash_before_a_picture_leaves_it_a_picture() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    done = note_images.rewrite("\\\\![Revenue](chart.svg)", uploads)
    assert done.body == "\\\\![Revenue](/artifacts/abc/raw)"
    assert done.replaced == 1


def test_escaped_backticks_open_no_code_span() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    done = note_images.rewrite("\\` ![x](chart.svg) \\` and `real`", uploads)
    assert "![x](/artifacts/abc/raw)" in done.body
    assert done.replaced == 1


def test_nested_parentheses_in_a_markdown_image_target_are_matched() -> None:
    uploads = [note_images.Uploaded("chart(draft(2)).png", "abc")]
    done = note_images.rewrite("![x](images/chart(draft(2)).png)", uploads)
    assert done.body == "![x](/artifacts/abc/raw)"
    assert done.replaced == 1


def test_escaped_parentheses_in_a_markdown_image_target_match_the_file() -> None:
    uploads = [note_images.Uploaded("chart(draft).png", "abc")]
    done = note_images.rewrite("![x](images/chart\\(draft\\).png)", uploads)
    assert done.body == "![x](/artifacts/abc/raw)"
    assert done.replaced == 1
    assert done.unreferenced == ()


def test_an_angle_bracketed_target_keeps_nested_parentheses_and_spaces() -> None:
    uploads = [note_images.Uploaded("chart (draft (2)).png", "abc")]
    done = note_images.rewrite("![x](<images/chart (draft (2)).png>)", uploads)
    assert done.body == "![x](/artifacts/abc/raw)"
    assert done.replaced == 1


def test_a_nested_target_keeps_its_title() -> None:
    uploads = [note_images.Uploaded("chart(draft(2)).png", "abc")]
    done = note_images.rewrite('![x](images/chart(draft(2)).png "Q3")', uploads)
    assert done.body == '![x](/artifacts/abc/raw "Q3")'


def test_single_quoted_and_parenthesised_titles_are_kept() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    assert note_images.rewrite("![x](chart.svg 'Q3')", uploads).body == (
        "![x](/artifacts/abc/raw 'Q3')"
    )
    assert note_images.rewrite("![x](chart.svg (Q3))", uploads).body == (
        "![x](/artifacts/abc/raw (Q3))"
    )


def test_a_nested_target_inside_code_is_left_alone() -> None:
    uploads = [note_images.Uploaded("chart(draft(2)).png", "abc")]
    body = "Write `![x](images/chart(draft(2)).png)` here."
    done = note_images.rewrite(body, uploads)
    assert done.body == body
    assert done.replaced == 0
    assert done.unreferenced == tuple(uploads)


def test_an_angle_bracketed_target_without_whitespace_before_its_title_is_left_alone() -> None:
    """VR-d3d00b76: gluing the title onto the artifact link broke the saved image."""
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    for title in ('"Q3"', "'Q3'", "(Q3)"):
        body = f"![x](<chart.svg>{title})"
        done = note_images.rewrite(body, uploads)
        assert done.body == body
        assert done.replaced == 0
        assert done.unreferenced == tuple(uploads)
        # The upload is still appended as its own working picture line.
        appended = note_images.append_unreferenced(done.body, done.unreferenced)
        assert appended.endswith("![](/artifacts/abc/raw)\n")


def test_an_angle_bracketed_target_keeps_a_whitespace_separated_title() -> None:
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    for title in ('"Q3"', "'Q3'", "(Q3)"):
        done = note_images.rewrite(f"![x](<chart.svg> {title})", uploads)
        assert done.body == f"![x](/artifacts/abc/raw {title})"
        assert done.replaced == 1
        assert done.unreferenced == ()


def test_a_parenthesised_title_with_unescaped_nested_parentheses_is_left_alone() -> None:
    """VR-d3d00b76: that is not a title in CommonMark, so the image is not rewritten."""
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    body = "![x](chart.svg (Q3 (final)))"
    done = note_images.rewrite(body, uploads)
    assert done.body == body
    assert done.replaced == 0
    assert done.unreferenced == tuple(uploads)
    # Escaped parentheses inside a parenthesised title are still a title.
    done = note_images.rewrite(r"![x](chart.svg (Q3 \(final\)))", uploads)
    assert done.body == r"![x](/artifacts/abc/raw (Q3 \(final\)))"
    assert done.replaced == 1


def test_a_windows_separator_before_a_parenthesis_names_a_parenthesised_file() -> None:
    """VR-ebf5362e: in embeds and angle-bracketed targets a backslash is a separator."""
    cases = [
        (r"![[images\(draft).png]]", "(draft).png", "![](/artifacts/abc/raw)"),
        (r"![[images\)weird.png]]", ")weird.png", "![](/artifacts/abc/raw)"),
        (r"![x](<images\(1).png>)", "(1).png", "![x](/artifacts/abc/raw)"),
        (r"![x](<images\)weird.png>)", ")weird.png", "![x](/artifacts/abc/raw)"),
    ]
    for body, filename, expected in cases:
        done = note_images.rewrite(body, [note_images.Uploaded(filename, "abc")])
        assert done.body == expected
        assert done.replaced == 1
        assert done.unreferenced == ()


def test_an_angle_bracketed_destination_with_nested_parentheses_is_rewritten() -> None:
    uploads = [note_images.Uploaded("chart (draft (2)).png", "abc")]
    done = note_images.rewrite("![chart](<images/chart (draft (2)).png>)", uploads)
    assert done.body == "![chart](/artifacts/abc/raw)"
    assert done.replaced == 1
    assert done.unreferenced == ()


def test_a_percent_encoded_separator_before_a_parenthesis_names_a_parenthesised_file() -> None:
    """Greptile P2 on #450: ``%5C`` decodes to a separator, never to a Markdown escape."""
    cases = [
        ("![x](images%5C(draft).png)", "(draft).png"),
        ("![x](<images%5C)weird.png>)", ")weird.png"),
    ]
    for body, filename in cases:
        done = note_images.rewrite(body, [note_images.Uploaded(filename, "abc")])
        assert done.body == "![x](/artifacts/abc/raw)"
        assert done.replaced == 1
        assert done.unreferenced == ()


def test_skipped_image_syntax_does_not_swallow_a_later_image_on_the_line() -> None:
    """VR-d52826b9: example syntax in code or after an escape must not hide a real image."""
    uploads = [note_images.Uploaded("chart.svg", "abc")]
    cases = [
        "Use `![alt](url '` ![Revenue](chart.svg) `')` done",
        "Use `![alt](url (` ![Revenue](chart.svg) `))` done",
        'Use `![alt](url "` ![Revenue](chart.svg) `")` done',
        r"Write \![alt](url 'see ![Revenue](chart.svg)') end",
        r"Write \![alt](url (see ![Revenue](chart.svg))) end",
        r'Write \![alt](url "see ![Revenue](chart.svg)") end',
    ]
    for body in cases:
        done = note_images.rewrite(body, uploads)
        assert done.replaced == 1
        assert done.unreferenced == ()
        assert "![Revenue](/artifacts/abc/raw)" in done.body
        assert "![Revenue](chart.svg)" not in done.body


def test_many_code_spans_and_references_do_not_rescan_every_span(monkeypatch) -> None:
    calls = 0
    real_bisect_right = note_images.bisect_right

    def counted(starts, position):
        nonlocal calls
        calls += 1
        return real_bisect_right(starts, position)

    monkeypatch.setattr(note_images, "bisect_right", counted)
    count = 500
    body = "\n\n".join(f"`code {i}` and ![x](images/chart{i}.png)" for i in range(count))
    uploads = [
        note_images.Uploaded(filename=f"chart{i}.png", artifact_id=f"a{i}") for i in range(count)
    ]

    done = note_images.rewrite(body, uploads)

    assert done.replaced == count
    assert done.unreferenced == ()
    assert 0 < calls <= 4 * count
