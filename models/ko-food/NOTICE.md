# 한국어 문장 임베딩

[kekeappa/kor-static-embedding-128](https://huggingface.co/kekeappa/kor-static-embedding-128/tree/8e3db42ad24d54cb4125558033fd89be2b8cd232)의 고정 버전을 사용합니다. 원본 모델과 이 디렉터리의 가중치 및 어휘에는 [Apache License 2.0](LICENSE.txt)이 적용됩니다.

`vectors.npy`는 원본 `embedding.weight`의 32,000 × 128 행렬을 float32에서 float16으로 변환한 파일입니다. `vocab.json`은 원본 WordPiece 어휘를 토큰 ID 순으로 담습니다. 학습된 가중치로 문장을 벡터화하고 한입픽에서 음식 취향과 메뉴의 유사도를 계산합니다.
