# Model probe

Run: 2026-12-22 15:18 UTC against `https://api.tokenfactory.nebius.com/v1/`

## NVIDIA / Nemotron models listed by `GET /v1/models`

- `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B`
- `nvidia/Nemotron-3.5-Super-VL`
- `nvidia/Nemotron-3_5-Lightning`

## Results

Tokens are input/output. Structured tests ask for a `Verdict` on a tiny claim (expected label: TRUE).

| Model | Plain chat | tool_forced | tool_auto | text_json | `<think>` in content | reasoning_content |
|---|---|---|---|---|---|---|
| `nvidia/Nemotron-3_5-Lightning` | OK: 'OK' (0.6s, 21/85) | OK TRUE (1.4s, 832/321) | OK TRUE (0.6s, 965/87) | OK TRUE (3.0s, 334/822) | no | yes |
| `nvidia/Nemotron-3.5-Super-VL` | OK: 'OK' (0.5s, 21/44) | OK TRUE (1.4s, 825/256) | OK TRUE (1.4s, 836/256) | OK TRUE (1.1s, 334/192) | no | yes |
| `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B` | OK: 'OK' (0.5s, 21/40) | OK TRUE (2.5s, 825/452) | OK TRUE (4.1s, 836/575) | OK TRUE (1.9s, 334/258) | no | no |

## Recommendation

```dotenv
MODEL_FAST=nvidia/Nemotron-3_5-Lightning
STRUCTURED_MODE_FAST=tool_forced
MODEL_JUDGE=nvidia/Nemotron-3.5-Super-VL
STRUCTURED_MODE_JUDGE=tool_forced
```
