from labelguard.knowledge.split import split_pages


SAMPLE = """
1 | Version-I (01.01.2020)
CHAPTER 1
GENERAL
1. Short Title. -(1) These regulations may be called the Example Regulations.
(2) They apply to pre-packaged foods sold in India.
2. Definitions. -(1) In these regulations, unless the context otherwise requires.
(a) "Label" means any tag, brand or mark.
3. Scope. These rules apply to every pre-packaged food offered to a consumer in India.
CHAPTER- 2
LABELLING
4. General Requirements. -(1) Every pre-packaged food shall be labeled with the required information.
22. Other matter. This section is outside the labelling and advertising filter used for the Act.
23. Packaging and labelling of foods. - Every package of food shall be labelled as prescribed.
24. Restrictions of advertisement. - No advertisement of a food shall be misleading.
25. Following section. - This later section should be excluded by the section filter.
"""


def test_regulations_split_on_numbered_headings():
    chunks = split_pages([(1, SAMPLE)])
    refs = [chunk.provision_ref for chunk in chunks]
    assert any(ref.endswith("1. Short Title") for ref in refs)
    assert any(ref.endswith("4. General Requirements") for ref in refs)
    general = next(chunk for chunk in chunks if chunk.provision_ref.endswith("4. General Requirements"))
    assert "Chapter" in general.provision_ref or "CHAPTER" in general.provision_ref
    assert "Every pre-packaged food shall be labeled" in general.text
    assert "misleading" not in general.text


def test_section_filter_keeps_labelling_and_advertising_only():
    chunks = split_pages([(1, SAMPLE)], section_filter={23, 24})
    numbers = {chunk.section_number for chunk in chunks}
    assert numbers == {23, 24}
    text = "\n".join(chunk.text for chunk in chunks)
    assert "Every package of food shall be labelled" in text
    assert "Following section" not in text


def test_version_header_is_removed():
    pages = []
    for index in range(1, 4):
        pages.append(
            (
                index,
                f"{index} | Version-VIII (09.09.2025)\n"
                f"{index}. Example rule. -(1) Every pre-packaged food shall carry distinct declaration {index} for the consumer.",
            )
        )
    chunks = split_pages(pages)
    assert len(chunks) == 3
    assert all("Version-VIII" not in chunk.text for chunk in chunks)
