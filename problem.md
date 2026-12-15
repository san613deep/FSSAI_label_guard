# Project Brief: AI-Based Food Label Compliance Analysis System

## 1. Project Overview

You are a developer or  AI engineer to build an **AI-powered food label compliance analysis system**.

Manufacturers design product labels for food, nutraceutical, and health-related products. However, these labels may contain:

- False or misleading claims.
- Claims that are not permitted under applicable regulations.
- Missing mandatory declarations.
- Incorrect or incomplete information.
- Incorrect wording or product descriptions.
- Other deficiencies that do not comply with food safety and labelling laws.

The purpose of this project is to build a system that can analyse a product label against the relevant **Food Safety and Standards regulations and other applicable provisions**.

The system should identify potential deficiencies, explain the applicable legal requirements, suggest corrections, and generate a detailed **Excel compliance report**.

---

# 2. Main Objective

The system should follow this workflow:

**Upload Product Label → Extract and Understand Label Content → Compare with Regulatory Requirements → Identify Deficiencies → Suggest Corrections → Generate Excel Report**

The goal is to help users answer the following questions:

1. What information, declarations, and claims are present on the label?
2. Are there any missing mandatory declarations?
3. Are there any false, misleading, exaggerated, or potentially non-compliant claims?
4. Which specific regulation or legal provision applies to each issue?
5. Why is the label potentially non-compliant?
6. What correction or action is recommended?

---

# 3. Input: Product Label Files

Initially, the system should support **PDF label files**.

An important challenge is that many of my labels are provided as **PDF artwork files** created in design software.

Therefore, the system should be able to handle:

- Normal text-based PDFs.
- Scanned PDFs.
- PDF artwork where text is not selectable.
- Text converted into images or graphical shapes.
- Multi-page labels.
- Labels containing multiple panels.

you need to be very carefull in extracting the content from the label as many it get mix up the content to each other  
to understnd it read this [label_understanding](http://understanding.md)

---

# 4. Regulatory Knowledge Base

The system will need a structured **regulatory knowledge base** containing the relevant Food Safety and Standards regulations, rules, provisions, clauses, amendments, and other applicable legal requirements.

The regulatory library should be designed so that new documents can be added in the future.

For each regulatory provision, the system should ideally store information such as:

- Regulation name.
- Provision or clause number.
- Regulatory requirement.
- Product categories to which it applies.
- Source document and reference.

The system should be designed in a modular way so that regulations can be updated or expanded without rebuilding the entire application.

I already have the initial regulatory document library stored locally on my computer at:

`C:\Users\podda\OneDrive\Documents\FSSAI_Regulatory_Library`

---

# 5. Label Analysis

After a label is uploaded, the system should analyse the extracted information and identify potential compliance issues.

The analysis should include, where applicable:

### A. Mandatory Labelling Requirements

Check whether mandatory declarations and required information are present and correctly stated.

### B. Claims and Marketing Statements

Identify claims that may be:

- False.
- Misleading.
- Exaggerated.
- Unsupported.
- Not permitted under the applicable regulations.

### C. Missing or Incorrect Information

Identify potential issues such as:

- Missing mandatory declarations.
- Incorrect wording.
- Incorrect product descriptions.
- Incomplete information.
- Potentially non-compliant statements.

### D. Product Category

Different product categories may have different regulatory requirements.

The system should attempt to identify the product category from the label. If the category cannot be determined with sufficient confidence, the user should be able to select or confirm the category before the final analysis.

---

# 6. Regulation-Based Findings

The system should not simply provide a general AI opinion.

Each compliance finding should be connected, where possible, to the relevant regulatory requirement.

For every identified issue, the system should provide:

1. **What was found on the label.**
2. **What the potential deficiency is.**
3. **Which regulation or provision applies.**
4. **Why the issue may be non-compliant.**
5. **What correction is recommended.**
6. **What further action or verification may be required.**

The system may use AI to understand the label and interpret the regulatory requirements, but the final findings should be as **traceable and evidence-based as possible**.

---

# 7. Expected Output: Excel Compliance Report

The main output of the system should be a professional **Excel compliance report**.

I will provide a sample Excel report as a reference for the expected format.

The generated Excel workbook should contain the following sheets.

## Sheet 1: Deficiency Review

This will be the main detailed analysis sheet.

Each row should represent one compliance issue or review point.

Suggested columns include:

| Label Element / Topic | Applicable Regulation / Provision | Existing Declaration | Deficiency Observed | Exact Correction / Suggested Wording | Corrective Action / Evidence Required | Risk Category | Regulatory Justification / Risk Rationale | Supporting Verification / Reference |
| --------------------- | --------------------------------- | -------------------- | ------------------- | ------------------------------------ | ------------------------------------- | ------------- | ----------------------------------------- | ----------------------------------- |

### Column Description

**Label Element / Topic**  
The area of the label being reviewed, such as ingredients, product description, nutrition information, health claims, warnings, or mandatory declarations.

**Applicable Regulation / Provision**  
The relevant regulation, rule, provision, or clause.

**Existing Declaration**  
The actual statement or information found on the uploaded label.

**Deficiency Observed**  
A clear explanation of the potential compliance issue.

**Exact Correction / Suggested Wording**  
The recommended correction or alternative wording.

**Corrective Action / Evidence Required**  
Any additional action, verification, or supporting evidence needed.

**Risk Category**  
The system should classify the issue based on its seriousness.

**Regulatory Justification / Risk Rationale**  
An explanation of why the issue is important and how it relates to the regulatory requirement.

**Supporting Verification / Reference**  
The source provision or additional verification required.

---

## Sheet 2: Risk Guide

The workbook should include a guide explaining the risk categories.

Suggested categories:

### High Risk

A potentially serious regulatory issue that may require immediate attention before product approval or market release.

### Moderate Risk

A compliance issue that requires correction or verification before finalising the label.

### Low Risk

A relatively minor issue involving wording, consistency, presentation, or factual verification.

The risk classification should be configurable and based on the nature of the regulatory issue.

---

## Sheet 3: Executive Summary

The Excel workbook should include an executive summary containing information such as:

- Product name.
- Product category.
- Regulations reviewed.
- Total number of observations.
- Number of high-risk observations.
- Number of moderate-risk observations.
- Number of low-risk observations.
- Major issues requiring immediate attention.

This sheet should provide a quick overview of the label's compliance status.

---

# 8. Suggested Corrected Content

For every issue, the system should provide a clear recommendation.

For example:

**Existing Label Statement:**  
A claim currently present on the label.

**Deficiency:**  
Explanation of why the statement may be false, misleading, or non-compliant.

**Regulatory Reference:**  
The relevant regulation or provision.

**Suggested Correction:**  
Recommended wording or action to make the statement compliant, where an appropriate correction can be suggested.

The first version does **not need to automatically redesign the graphical label artwork**.

The priority is to generate accurate correction recommendations and structured compliance findings.

Automatic generation of revised label artwork can be considered in a future phase.

---

# 9. User Interface Requirements

The first version can have a simple web-based interface containing:

1. **Upload Label** – Upload a PDF file.
2. **Product Category** – Allow the user to select or confirm the product category.
3. **Analyse Label** – Start the compliance analysis.
4. **Processing Status** – Show the progress of extraction and analysis.
5. **Results Screen** – Display the identified issues.
6. **Download Excel Report** – Download the final compliance report.

The interface does not need to be highly complex. The main focus should be the accuracy and reliability of the analysis.

---

# 10. Scope of the First Version

The priority for the first version is:

**PDF Upload → Text Extraction/OCR → Label Understanding → Regulation-Based Analysis → Deficiency Detection → Suggested Corrections → Risk Classification → Excel Report**

The first version should focus on creating **accurate, structured, and traceable compliance reports**.

Automatic redesign or generation of the complete graphical label artwork is not required in the first version.

---

# 11. Reference Materials

I will provide the freelancer with:

- Sample product label PDFs. (sample labels is at C:\Users\podda\OneDrive\Documents\sample_label)
- Relevant Food Safety and Standards regulations and provisions.
- A sample Excel compliance report showing the expected output format.

you should use these materials to understand the expected input, regulatory requirements, and output format.