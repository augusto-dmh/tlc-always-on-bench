#!/usr/bin/env bash
cd ~/projects/tlc-always-on-bench
for d in monica coolify; do for t in $d/tasks/*/; do id=$(basename $t); m=$(python3 -c "import json;print(json.load(open('$t/meta.json'))['merge'])")
  for w in bench2/verify/$id/wt-*; do [ -d "$w" ] && git -C $d/repo worktree remove --force "$PWD/$w" 2>/dev/null; done
  docker run --rm -v $PWD/bench2/verify:/v monica-bench:php85 rm -rf /v/$id; git -C $d/repo worktree prune
  bench2/verify_task.sh $PWD/$d/repo $m $PWD/bench2/verify/$id 2>&1 | sed "s/^/$id /"
  python3 bench2/f2p.py $id
done; done
