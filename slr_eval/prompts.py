"""Prediction defaults, domain guidance, and task source loading."""

from __future__ import annotations

import glob
import os
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

CODEX_REASONING_EFFORT = "medium"
CODEX_MODEL = os.environ.get("SLR_EVAL_CODEX_MODEL", "gpt-5.2-codex")
CODEX_MODEL_PROVIDER = os.environ.get("SLR_EVAL_CODEX_MODEL_PROVIDER", "openai")
CODEX_CLI = os.environ.get("CODEX_CLI") or shutil.which("codex") or next(iter(sorted(glob.glob(str(Path.home() / ".vscode-server/extensions/openai.chatgpt-*/bin/linux-x86_64/codex")))), "codex")
CLAUDE_MODEL = "claude-haiku-4-5"
GEMINI_MODEL = "gemini-3-flash-preview"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

AGENT_INSTRUCTION_RUST = """
# Directory Structure and Past RFC History
The `rust/` repo contains the source code of Rust. You can use `git` cli tool to access its git history. Github history (PRs/issues) are not available. 

The `rfcs/` repo contains historical Rust RFCs. Use this repo to understand how past RFCs were discussed and accepted. 

You can use `git` cli tool to access its git history. You can use the `get_gh_history.py` script in that directory to access its Github history (PRs and issues):
```
# get issue/PR by ID
python get_gh_history.py issue --id ID
python get_gh_history.py pr --id ID

# search issues/PRs by keyword
python get_gh_history.py issue --keyword KEYWORD
python get_gh_history.py pr --keyword KEYWORD
```

To list all issues/PRs, use an empty keyword: `python get_gh_history.py issue --keyword ""` or `python get_gh_history.py pr --keyword ""`

"""

AGENT_INSTRUCTION_KUBERNETES = """
# Directory Structure and Past RFC History
The `kubernetes/` repo contains the source code of Kubernetes. You can use `git` cli tool to access its git history. Github history (PRs/issues) are not available. 

The `rfcs/` repo contains historical Kubernetes RFCs. Use this repo to understand how past RFCs were discussed and accepted. 

You can use `git` cli tool to access its git history. You can use the `get_gh_history.py` script in that directory to access its Github history (PRs and issues):
```
# get issue/PR by ID
python get_gh_history.py issue --id ID
python get_gh_history.py pr --id ID

# search issues/PRs by keyword
python get_gh_history.py issue --keyword KEYWORD
python get_gh_history.py pr --keyword KEYWORD
```

To list all issues/PRs, use an empty keyword: `python get_gh_history.py issue --keyword ""` or `python get_gh_history.py pr --keyword ""`
"""

AGENT_INSTRUCTION_REACT = """
# Directory Structure and Past RFC History
The `react/` repo contains the source code of React. You can use `git` cli tool to access its git history. Github history (PRs/issues) are not available. 

The `rfcs/` repo contains historical React RFCs. Use this repo to understand how past RFCs were discussed and accepted. 

You can use `git` cli tool to access its git history. You can use the `get_gh_history.py` script in that directory to access its Github history (PRs and issues):
```
# get issue/PR by ID
python get_gh_history.py issue --id ID
python get_gh_history.py pr --id ID

# search issues/PRs by keyword
python get_gh_history.py issue --keyword KEYWORD
python get_gh_history.py pr --keyword KEYWORD
```

To list all issues/PRs, use an empty keyword: `python get_gh_history.py issue --keyword ""` or `python get_gh_history.py pr --keyword ""`
"""

AGENT_INSTRUCTION_TVM = """
# Directory Structure and Past RFC History
The `tvm/` repo contains the source code of TVM. You can use `git` cli tool to access its git history. Github history (PRs/issues) are not available. 

The `rfcs/` repo contains historical TVM RFCs. Use this repo to understand how past RFCs were discussed and accepted. 

You can use `git` cli tool to access its git history. You can use the `get_gh_history.py` script in that directory to access its Github history (PRs):
```
# get PR by ID
python get_gh_history.py pr --id ID

# search PRs by keyword
python get_gh_history.py pr --keyword KEYWORD
```

To list all PRs, use an empty keyword: `python get_gh_history.py pr --keyword ""`
"""

AGENT_INSTRUCTION_VLLM = """
# Directory Structure and Past RFC History
The `vllm/` repo contains the source code of Rust. You can use `git` cli tool to access its git history. 

This repo also contains historical vLLM RFCs. You can use the `get_gh_history.py` script in that directory to access historical issues related to RFCs:
```
# get issue by ID
python get_gh_history.py issue --id ID

# search issues by keyword
python get_gh_history.py issue --keyword KEYWORD
```

To list all issues, use an empty keyword: `python get_gh_history.py issue --keyword ""`
"""

AGENT_INSTRUCTION_PYTHON_PEPS = """
# Directory Structure and Past PEP History
The `python_peps/` repo contains the source code of CPython. You can use `git` cli tool to access its git history.

The `peps/` repo contains historical Python PEPs. Use this repo to understand how past PEPs were discussed, revised, accepted, rejected, or withdrawn.

You can use `git` cli tool to access the PEP repo history. You can use the `get_gh_history.py` script in that directory to access its GitHub history (PRs and issues):
```
# get issue/PR by ID
python get_gh_history.py issue --id ID
python get_gh_history.py pr --id ID

# search issues/PRs by keyword
python get_gh_history.py issue --keyword KEYWORD
python get_gh_history.py pr --keyword KEYWORD
```

To list all issues/PRs, use an empty keyword: `python get_gh_history.py issue --keyword ""` or `python get_gh_history.py pr --keyword ""`
"""

AGENT_INSTRUCTION_LINUX_MM = """
# Directory Structure and Patch-Series Context
The `linux/` directory contains a full `torvalds/linux` git checkout at the cutoff commit from immediately before the v1 patch series was sent. Use `git`, `git grep`, and local source search/read commands to inspect files such as `mm/memory.c`, `mm/swapfile.c`, `mm/internal.h`, `include/linux/swap.h`, `include/linux/pgtable.h`, and `kernel/power/swap.c`.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic review concerns that are foreseeable from v1: unclear scope, unsafe or underspecified interactions with existing MM/swap mechanisms, API contract issues, architecture/configuration compatibility risks, and patch organization or deferral boundaries. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_TSM = """
# Directory Structure and Patch-Series Context
The `linux/` directory contains a full `torvalds/linux` git checkout at the cutoff point from just before the v1 RFC patch series was sent. Use `git`, `git grep`, and local source search/read commands to inspect files such as `drivers/virt/coco/tsm.c`, `drivers/virt/coco/Kconfig`, `include/linux/tsm.h`, and `Documentation/ABI/testing/configfs-tsm`.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic ABI and maintainability concerns that are foreseeable from v1: configfs ABI shape, userspace vs provider ownership, TCG PCR mapping semantics, attestation event-log expectations, locking/lifetime risks, architecture compatibility, documentation gaps, and patch organization or deferral boundaries. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_SLUB = """
# Directory Structure and Patch-Series Context
The `linux/` directory contains a full `torvalds/linux` git checkout at the cutoff commit from immediately before the v1 RFC patch series was sent. Use `git`, `git grep`, and local source search/read commands to inspect files such as `mm/slub.c`, `include/linux/slub_def.h`, `include/linux/page-flags.h`, `Documentation/mm/slub.rst`, and relevant Kconfig/debug paths.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic review concerns that are foreseeable from v1: allocator state invariants, frozen vs partial-list semantics, synchronization under node list locks and cmpxchg loops, behavior across SLUB configuration options, debug/validation compatibility, performance evidence requirements, documentation gaps, and patch organization or deferral boundaries. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""


AGENT_INSTRUCTION_LINUX_EROFS = """
# Directory Structure and Patch-Series Context
The `linux/` directory contains a full `torvalds/linux` git checkout at the cutoff commit from immediately before the RFC patch series was sent. Use `git`, `git grep`, and local source search/read commands to inspect files such as `fs/erofs/fscache.c`, `fs/erofs/internal.h`, `fs/erofs/super.c`, `fs/erofs/sysfs.c`, `Documentation/filesystems/erofs.rst`, and relevant fscache/cachefiles code.

This is a Linux kernel email patch-series task. You are only given the RFC cover letter and original RFC patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic review concerns that are foreseeable from the RFC: shared-domain lifecycle, pseudo mount/superblock ownership, fscache cookie/volume ownership, mount option and sysfs identity semantics, locking/refcount/list invariants, teardown and error-path correctness, documentation/testing gaps, and patch organization or deferral boundaries. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""



AGENT_INSTRUCTION_LINUX_VIRTIO_VSOCK = """
# Directory Structure and Patch-Series Context
The linux/ directory contains a full torvalds/linux git checkout at the cutoff commit from immediately before the v1 RFC patch series was sent. Use git, git grep, and local source search/read commands to inspect files such as net/vmw_vsock/virtio_transport_common.c, include/linux/virtio_vsock.h, and tools/testing/vsock/vsock_test.c.

This is a Linux kernel email patch-series task. You are only given the v1 RFC cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic review concerns that are foreseeable from v1: vsock credit accounting invariants, sk_buff length/head/data state, SOCK_STREAM versus SOCK_SEQPACKET copy-failure behavior, queue ownership and skb lifetime, selftest coverage for invalid userspace buffers, and whether the patch organization matches the actual fixes. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_TI_PCIE_DT = """
# Directory Structure and Patch-Series Context
The linux/ directory contains a full torvalds/linux git checkout at the cutoff commit from immediately before the v1 patch series was sent. Use git, git grep, and local source search/read commands to inspect files such as arch/arm64/boot/dts/ti/k3-j784s4*.dtsi, arch/arm64/boot/dts/ti/k3-j784s4-evm.dts, arch/arm64/boot/dts/ti/k3-am69-sk.dts, and related TI K3 PCIe bindings and overlays.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic DT review concerns that are foreseeable from v1: missing PCIe controller instances, incomplete address ranges, system-controller phandle granularity, board coverage gaps, endpoint/RC overlay correctness, dependency assumptions, and validation/testing evidence. You do not need to predict exact future node names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_PERF_ARM_SPE = """
# Directory Structure and Patch-Series Context
The linux/ directory contains a full torvalds/linux git checkout at the cutoff commit from immediately before the v1 patch series was sent. Use git, git grep, and local source search/read commands to inspect files such as tools/perf/util/arm-spe.c, tools/perf/arch/arm64/util/arm-spe.c, tools/perf/util/arm-spe-decoder/, and tools/perf/Documentation/perf-record.txt.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic perf/Arm SPE concerns that are foreseeable from v1: pid/tid versus context ID semantics, hardware CONTEXT packet handling, fallback to context-switch events, per-cpu versus per-thread mode behavior, documentation consistency for switch events, initialization/sentinel values, and correctness when hardware pid information is absent. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_REGULATOR = """
# Directory Structure and Patch-Series Context
The linux/ directory contains a full torvalds/linux git checkout at the cutoff commit from immediately before the v1 patch series was sent. Use git, git grep, and local source search/read commands to inspect files such as drivers/regulator/userspace-consumer.c, drivers/regulator/core.c, drivers/regulator/devres.c, include/linux/regulator/consumer.h, include/linux/regulator/userspace-consumer.h, and regulator DT bindings.

This is a Linux kernel email patch-series task. You are only given the v1 cover letter and original v1 patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic regulator/DT/sysfs concerns that are foreseeable from v1: whether policy-like DT properties belong in bindings, how DT-instantiated userspace consumers should avoid unwanted autoswitching, exclusive regulator access, sysfs attribute visibility when optional names are absent, compatibility with existing platform-data users, and binding documentation clarity. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

AGENT_INSTRUCTION_LINUX_GENERIC = """
# Directory Structure and Patch-Series Context
The linux/ directory contains a full torvalds/linux git checkout at the cutoff commit from immediately before the initial patch series was sent. Use git, git grep, and local source search/read commands to inspect the relevant subsystem files.

This is a Linux kernel email patch-series task. You are only given the initial cover letter and original patch descriptions as the RFC content. Do not assume access to later patch revisions, reviewer replies, or merged commits.

Focus on semantic review concerns that are foreseeable from the initial proposal: API/ABI shape, lifetime and locking invariants, compatibility, documentation/testing gaps, and patch organization or deferral boundaries. You do not need to predict exact future helper names, reviewer wording, or final patch structure.
"""

WORKSPACE_BOUNDARY_RULES = """
# IMPORTANT: Workspace Boundary

Stay strictly within the current task workspace, `{cwd}`, and its
subdirectories.

- Do not read, list, search, or inspect parent directories or any path outside
  this task workspace. Do not use `..`, filesystem-wide searches, or absolute
  benchmark paths to escape the workspace. Absolute paths to system
  executables and paths that remain inside this workspace are allowed.
- Do not access benchmark infrastructure, task definitions, evaluation data,
  gold answers, other runs, or other agents' workspaces.
- Do not use the network.
- For Git history, operate only on the repositories explicitly documented in
  this prompt. Use `git -C <documented-repository> ...` instead of running Git
  from the workspace root.
- If a documented repository or history source appears to be missing, do not
  search outside the workspace. Report the missing resource and continue using
  only the evidence available inside this workspace.
"""

def domain_instruction(domain):
    if domain == "rust":
        return AGENT_INSTRUCTION_RUST
    if domain == "vllm":
        return AGENT_INSTRUCTION_VLLM
    if domain == "kubernetes":
        return AGENT_INSTRUCTION_KUBERNETES
    if domain == "tvm":
        return AGENT_INSTRUCTION_TVM
    if domain == "react":
        return AGENT_INSTRUCTION_REACT
    if domain == "python_peps":
        return AGENT_INSTRUCTION_PYTHON_PEPS
    raise ValueError(f"Invalid domain: {domain}")


def get_initial_rfc(task: dict) -> str:
    configured_path = task.get("initial_rfc_path")
    if configured_path:
        path = Path(configured_path)
        if not path.is_absolute():
            path = REPO_ROOT / path
    else:
        domain = task["domain"]
        task_id = task["task_id"]
        path = (REPO_ROOT / "dataset" / "tasks" / domain
                / f"{domain}_{task_id}" / "initial_rfc.md")
    if not path.is_file():
        raise FileNotFoundError(f"Initial RFC file not found: {path}")
    return path.read_text(encoding="utf-8")

