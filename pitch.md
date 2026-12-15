# FSSAI LabelGuard

## Client pitch

FSSAI LabelGuard is a local review tool for food and nutraceutical labels in India. It reads a product-label PDF, extracts the wording and nutrition information, checks that text against a stored set of FSSAI and related provisions, and writes an Excel workbook of potential deficiencies for a person to confirm.

It is built for a first-pass compliance review on the client's own computer. Label images and text stay on that machine. The current build does not call a paid cloud model and does not require an API key.

The workbook is an aid for a trained reviewer. It is not a legal opinion, and it is not a certificate of compliance.

## What the project does

A review follows one path:

1. The operator supplies a label as a PDF, through the web page or the command line.
2. The tool reads the PDF text layer, uses Tesseract where the text layer is thin, and, when vision is turned on, asks a local vision model to read page images and nutrition columns.
3. It proposes a product category. If the category is uncertain, the review waits until a person confirms it.
4. It selects relevant provisions from a local store and runs deterministic checks for missing or incomplete declarations, including batch and date marking, net quantity, mandatory wording, claims, and related label quality issues.
5. A second local model drafts the finding text. Citations are kept tied to the provision that was retrieved.
6. The result is an Excel workbook with a deficiency review, a risk guide, an executive summary, and an extraction summary. A language sheet is added when grammar flags are present.

The report lists problems. It does not list items that passed. An empty list means the tool did not raise a deficiency. It does not prove that the label complies with the law.

The current store holds 903 provisions drawn from:

- Food Safety and Standards (Labelling and Display) Regulations, 2020
- Food Safety and Standards (Advertising and Claims) Regulations, 2018
- The 2016 regulations on health supplements, nutraceuticals, food for special dietary use, food for special medical purpose, functional food, and novel food
- Legal Metrology (Packaged Commodities) Rules, 2011
- Labelling sections of the Food Safety and Standards Act, 2006

Later amendments that were not ingested are outside the review. Every citation should be checked against the source document.

## How a client uses it

Two interfaces ship with the project.

**Web page.** On the review computer, open `http://127.0.0.1:8000`. Upload a PDF, optionally set the category and the product name, and choose whether the local vision model should read the page image. When the job finishes, download the workbook.

**Command line.** One command reviews a single PDF and writes the workbook to a chosen path. The same command can be repeated, or scripted, across a folder of labels. There is no separate batch-upload screen. Throughput comes from running the one-label review as many times as the folder requires.

Supported category choices are health supplement, nutraceutical, food for special dietary use, proprietary food, general packaged food, and other.

## Strengths

**Privacy of the label artwork.** Reading, checking, and drafting all happen on the local machine. The default vision model is `qwen2.5vl:3b-q4_K_M`. The default review model is `qwen2.5:7b`. Both run through Ollama on that computer. Page images are not sent to a cloud API.

**A stored rule base, not a free-form chat.** Findings are grounded in ingested provisions and in checks written for label declarations. The review model drafts language. It does not invent the regulation list.

**More than one product category.** The same pipeline covers supplements, nutraceuticals, foods for special dietary use, proprietary foods, and general packaged foods. When the label does not name its category clearly, the tool stops and asks for confirmation instead of guessing past a confidence threshold of 0.6.

**Two ways to work.** A reviewer can use the browser. A technical operator can use the command line, including a scripted pass over many PDFs.

**Controls that change a review without rewriting the page.** The operator can turn the vision model off and read the PDF text layer only, can set the category, and can point the tool at different local Ollama model names. The checks themselves live in the project code, so a developer can add or tighten a rule for a client. This is developer-level customization, not a no-code rule editor.

**An open-source local stack.** The application is Python, FastAPI, Uvicorn, Tesseract, PyMuPDF, pypdfium2, openpyxl, and Ollama. There is no per-label licence fee and no per-label model invoice in the current design.

**A workbook a reviewer can file.** The Excel output is the deliverable: deficiencies, risk notes, what was extracted, and the disclaimer on the sheet itself.

## Why a client would choose it

Manual label review is slow because a person has to read small type, nutrition panels, and mandatory sentences, then find the matching rule. LabelGuard does that first pass and hands back a short list of possible gaps, each tied to a provision. The reviewer's time moves to confirmation, correction, and judgement.

Cost stays predictable on a machine the client already controls. Local runs do not add a cloud-model charge for every label. A team that reviews many artworks can script the command line and collect one workbook per file. The same installation can serve a browser session for staff who do not use a terminal.

The rule set can be extended as the client's categories and house standards grow, because the checks and the provision store are part of the project rather than a closed vendor model. New regulations are added by ingesting source PDFs and, where needed, adjusting checks. They are not added by hoping a general chatbot remembers the gazette.

The honest commercial case is a faster, cheaper first pass with a person still accountable for the final view. It is a weak case if the client needs a signed legal clearance or a guarantee that every future amendment is already covered.

## Limitations and trade-offs

These limits are part of the product as it stands. They should be priced and planned for, not discovered after a pilot.

**A capable local machine.** The vision model in use is `qwen2.5vl:3b-q4_K_M`, about 3.2 GB, chosen so it can stay on a graphics card with about 4 GB of memory. The review model, `qwen2.5:7b`, needs additional memory. A laptop with a modest dedicated GPU is the intended setup. A machine with less video memory, or no GPU, may still run the models on the processor, and each label will take longer. Larger and more accurate vision weights, including the 7B vision model, need more RAM and more VRAM. They are not the default, because they do not fit the smaller card this build was tuned for.

**Ollama has to be running.** The website checks `http://127.0.0.1:11434/api/tags` when the page loads. If Ollama is closed, the page reports that Ollama is not running and vision and review drafting cannot proceed. Starting Ollama does not require a website restart. Refreshing the page is enough. The server still has to be up for every review.

**Stronger vision means a bigger machine, or a different design.** If a client needs a more accurate reader than `qwen2.5vl:3b`, the practical options are a more powerful GPU and a larger local model, or a future change that calls a paid vision API. The current code does not use a paid API, and it refuses cloud model names. Moving to a paid API would add a usage cost and would send label images off the machine, which removes the privacy advantage of the local design.

**Local use is free of hosting fees. A shared cloud website is not.** Running LabelGuard on the review PC has no hosting bill. Putting the website on a server for many offices means paying for that server. Putting the models on a cloud GPU means paying for that GPU as well. A cloud deployment also has to be designed so label files are not exposed. The application, as shipped, binds to this computer only.

**Setup is a technical task.** A new computer needs Python 3.12, the project virtual environment, Tesseract, Ollama, the two models, and one ingest of the regulatory PDFs. Staff who only upload labels should not have to do that setup. Someone who can follow the startup guide should. The website does not reload code by itself. After a software change, the site process has to be started again.

**The reader can miss or misread print.** Vision and OCR fail on faint type, stamps, and awkward layouts. The tool rejects files that are not readable PDFs, including images renamed as PDF and truncated files. A photograph of a pack has to be exported as a real PDF before upload. Findings can be wrong, incomplete, or cited to a provision that a lawyer would not rely on without reading the source page.

**Coverage is the ingested store.** The 903 provisions are a working set, not the whole of Indian food law. Amendments, product-specific standards, and advertising practice that were not ingested will not appear. Category confirmation is required when the label is ambiguous. The tool will not silently assign a category below its confidence threshold.

**One review at a time on the web page.** The page accepts one PDF per job. A large queue is a command-line or scripted job, not a multi-file drop zone. Long labels are limited by model time. The default wait for one model call is 180 seconds.

## What the client receives

For each reviewed PDF, a workbook of potential deficiencies, the extracted label fields, and a visible disclaimer:

> These observations are potential deficiencies for human review. They are not a legal opinion and they are not a certificate of compliance. An empty list does not prove that the label complies with the law. Confirm every citation against the source document, including later amendments that were not part of this review.

## Fit

LabelGuard fits a regulatory, quality, or design team that reviews Indian food and nutraceutical artwork often, wants the first pass on its own machines, and will keep a person responsible for the final reading.

It is a poor fit if the requirement is an unattended legal sign-off, a public website with no operations owner, or the highest available vision accuracy on a machine that cannot hold a larger model and cannot accept a paid API.
