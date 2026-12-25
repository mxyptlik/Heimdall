#!/usr/bin/env bash
set -u
: > /workspaces/t3-review-resume-done.txt

cat > /workspaces/t3-review-resume-func.txt <<'MSG'
The codespace was auto-stopped and restarted; your previous run ended before a final report. Continue from where you left off, then finish now with your final prioritized report. Stay inside your own worktree for all file reads, commands and temp files (for example .review-tmp/): do not access /tmp, /home, other /workspaces/agent-* worktrees or any external path; earlier reviewers were aborted by permission rejections there. Do not rerun long suites if you already have results. Keep the final report under ~2000 words: group findings Critical/High/Medium/Low, each with file:line, concrete evidence/repro, why it matters and suggested fix; end with a merge verdict and briefly list verified areas.
MSG

cat > /workspaces/t3-review-resume-bug.txt <<'MSG'
Your previous turn hit the output length limit. Stop investigating now: make no further tool calls and immediately output your final prioritized report from what you already know, under ~1500 words. Group findings Critical/High/Medium/Low, each with file:line, concrete evidence/repro, why it matters and suggested fix; end with a merge verdict and briefly list verified areas. If you need to read one or two files inside your own worktree to confirm line numbers you may, but stay inside /workspaces/agent-t3-review-bug (never /tmp, /home, other /workspaces/agent-* worktrees or external paths) and then report.
MSG

cat > /workspaces/t3-review-resume-sec.txt <<'MSG'
The codespace was auto-stopped and restarted; your previous run ended before a final report. Continue from where you left off, then finish now with your final prioritized security report. Stay inside your own worktree for all file reads, commands and temp files (for example .review-tmp/): do not access /tmp, /home, other /workspaces/agent-* worktrees or any external path; earlier reviewers were aborted by permission rejections there. Do not rerun long suites if you already have results. Keep the final report under ~2000 words: group findings Critical/High/Medium/Low, each with file:line, concrete evidence/repro, impact and suggested fix; end with a security verdict and briefly list areas verified safe.
MSG

run() {
  id="$1"; dir="$2"; sid="$3"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-review-$id" timeout 10800 opencode run \
      -m opencode-go/subq-savant-1.5 \
      -s "$sid" \
      "$(cat "/workspaces/t3-review-resume-$id.txt")" \
      >> "/workspaces/t3-review-$id.log" 2>&1 </dev/null
    echo "$id resume exit $?" >> /workspaces/t3-review-resume-done.txt
  ) &
}

run func /workspaces/agent-t3-review-func ses_d526f9d49ffeZ9VRsz2WFwuhU5
sleep 1
run bug /workspaces/agent-t3-review-bug ses_d526f86e7ffe6xtClqMErG5olz
sleep 1
run sec /workspaces/agent-t3-review-sec ses_d526f6a42ffex6bA8YoTh7ey9h
