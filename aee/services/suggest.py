"""Draft text for AEESports posts. Built only from stored fields; nothing is invented."""
from .common import fmt_fee


def fixture_text(f):
    lines = ["⚽ AEESports | FULL TIME", "", f"{f['home_name']} {f['home_score']}–{f['away_score']} {f['away_name']}", "",
             f"Competition: {f['competition']}"]
    if f["round_label"]:
        lines.append(f["round_label"])
    return "\n".join(lines)


def transfer_text(t, tracked_names):
    to_tracked = t["to_club_name"] in tracked_names
    if to_tracked:
        line = (f"{t['to_club_name']} have signed {t['player_name']} on loan from {t['from_club_name']}."
                if t["kind"] == "loan" else
                f"{t['to_club_name']} have completed the signing of {t['player_name']} from {t['from_club_name']}.")
    else:
        line = (f"{t['player_name']} has joined {t['to_club_name']} on loan from {t['from_club_name']}."
                if t["kind"] == "loan" else
                f"{t['player_name']} has left {t['from_club_name']} to join {t['to_club_name']}.")
    out = ["🚨 AEESports | TRANSFER NEWS", "", line]
    if t["fee_amount"] is not None:
        out.append(f"Transfer fee: {fmt_fee(t['fee_amount'], t['kind'])}.")
    return "\n".join(out)


def turkish_transfer(t):
    labels = {"rumor":"TRANSFER İDDİASI", "talks":"GÖRÜŞMELER", "agreed":"ANLAŞMA SAĞLANDI", "official":"RESMÎ TRANSFER", "failed":"TRANSFER İPTAL"}
    status = t["transfer_status"]
    text = f"🚨 {labels[status]} | {t['player_name']}\n\n{t['from_club_name']} → {t['to_club_name']}"
    if t["fee_amount"] is not None:
        text += f"\nBonservis: {fmt_fee(t['fee_amount'], t['kind'])}"
    return text + "\n\nFM26 · AEESports"
