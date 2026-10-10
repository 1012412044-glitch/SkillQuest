from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import relationship

from extensions import db


class Topic(db.Model):
    """Empty extraction target; topic banks are a later phase."""

    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("unit_id", "name", name="uq_unit_topic_name"),)

    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("units.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(255), nullable=False)
    topic_bank_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "topic_banks.id",
            ondelete="RESTRICT",
            name="fk_topics_topic_bank_id_topic_banks",
        ),
        nullable=False,
        index=True,
    )

    unit = relationship("Unit", back_populates="topics")
    topic_bank = relationship("TopicBank", back_populates="topics")