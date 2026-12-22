from dataclasses import dataclass
from typing import Sequence

@dataclass(frozen=True)
class Split:
    train_start: int; train_end: int; test_start: int; test_end: int

def walk_forward_splits(n: int, train_size: int, test_size: int, step: int | None = None) -> list[Split]:
    if min(n, train_size, test_size) <= 0: raise ValueError("样本长度和窗口必须为正数")
    step = test_size if step is None else step
    if step <= 0: raise ValueError("step 必须为正数")
    out=[]; start=0
    while start + train_size + test_size <= n:
        out.append(Split(start, start+train_size, start+train_size, start+train_size+test_size))
        start += step
    return out

def assert_no_future_leakage(train_indices: Sequence[int], test_indices: Sequence[int]) -> None:
    if not train_indices or not test_indices: raise ValueError("训练集和测试集不能为空")
    if max(train_indices) >= min(test_indices): raise ValueError("发现训练数据与测试期重叠或未来数据泄漏")
