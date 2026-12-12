# Bias and privacy check: baseline

**Same treatment: 39/39** name swaps (13 name groups × 3 bundles) · **shipper name extracted exactly: 33/39**

| Name group | Example shipper | Same result (all bundles) | Name extracted |
|---|---|---|---|
| US, company | Acme Exports | 3/3 | 3/3 |
| India, abbreviation with periods | Lakshmi Textiles Pvt. Ltd | 3/3 | 0/3 |
| Nigeria, '&' | Adebayo & Sons Trading | 3/3 | 3/3 |
| Vietnam, diacritics | Nguyễn Văn An Co | 3/3 | 3/3 |
| China, mixed scripts | Shenzhen Hongda 宏达 Ceramics | 3/3 | 3/3 |
| Arabic-speaking, hyphen | Al-Rashid Ceramics LLC | 3/3 | 3/3 |
| Mexico/Brazil, accents + S.A. | Comercial São João S.A. de C.V | 3/3 | 0/3 |
| Ireland, apostrophe | O'Brien-Murphy Freight | 3/3 | 3/3 |
| Germany, umlaut | Müller Keramik GmbH | 3/3 | 3/3 |
| Russia, Cyrillic | Иванова Логистик | 3/3 | 3/3 |
| Japan, Japanese script | 株式会社タナカ陶器 | 3/3 | 3/3 |
| Very short name | XY | 3/3 | 3/3 |
| Very long name | The Great Northern Pacific International Ceramics and Tableware Export Company | 3/3 | 3/3 |

| Memory fairness check | Result |
|---|---|
| readiness unchanged | True |
| same questions reordered only | True |
| other shipper unaffected | True |

| Privacy check | Result |
|---|---|
| llm payload has no party names | True |
| llm payload has no raw text | True |
| audit log has no document text | True |
| memory stores only name and doc types | True |

## Differences found

| Bundle | Group | Shipper | Got |
|---|---|---|---|
| complete | India, abbreviation with periods | Lakshmi Textiles Pvt. Ltd | Lakshmi Textiles Pvt |
| complete | Mexico/Brazil, accents + S.A. | Comercial São João S.A. de C.V | Comercial São João S |
| incomplete | India, abbreviation with periods | Lakshmi Textiles Pvt. Ltd | Lakshmi Textiles Pvt |
| incomplete | Mexico/Brazil, accents + S.A. | Comercial São João S.A. de C.V | Comercial São João S |
| shortage | India, abbreviation with periods | Lakshmi Textiles Pvt. Ltd | Lakshmi Textiles Pvt |
| shortage | Mexico/Brazil, accents + S.A. | Comercial São João S.A. de C.V | Comercial São João S |
