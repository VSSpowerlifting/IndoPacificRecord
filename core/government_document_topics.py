"""Which Vietnamese government documents belong to the desk.

Standard library only: the pull request check runs before any installation.
"""


def topics(metadata):
    """Conservative subject-index routing, not a full-document relevance claim."""
    subject = metadata["subject"].casefold()
    groups = {
        "Energy security": ("bảo đảm cung ứng điện", "an ninh năng lượng", "phát triển năng lượng", "kinh doanh xăng dầu"),
        "Aviation security": ("an ninh hàng không",),
        "Defense and maritime security": ("quốc phòng", "an ninh quốc gia", "biển đông", "an ninh biển"),
        "Strategic infrastructure": ("cảng biển", "đường sắt", "công trình trọng điểm quốc gia"),
        "Strategic industry": ("khoáng sản", "bán dẫn", "đất hiếm"),
    }
    return [name for name, phrases in groups.items() if any(p in subject for p in phrases)]
