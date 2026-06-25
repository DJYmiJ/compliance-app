"""SQLAlchemy ORM models.

Two logical groups:

  PRODUCT SIDE  - User, Project, TestRecord, TestAttachment
                  (the app state: who owns what, and per-test progress/uploads)

  STANDARDS SIDE - Standard, StandardTest, StandardRevision
                  (the knowledge base: populated by seeds.py + importer.py)
"""

import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base


# --------------------------------------------------------------------------- #
# Product / app state
# --------------------------------------------------------------------------- #
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=True, index=True)
    password_hash = Column(String, nullable=True)  # populated when auth is wired up
    plan = Column(String, default="free")  # "free" | "paid"
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    projects = relationship("Project", back_populates="owner")


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    name = Column(String, nullable=False)
    product_json = Column(Text, nullable=False)  # serialised ProductInput
    meta_json = Column(Text, default="{}")  # manufacturer/DoC metadata
    status = Column(String, default="draft")  # draft|in_testing|complete
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    owner = relationship("User", back_populates="projects")
    test_records = relationship("TestRecord", back_populates="project", cascade="all, delete-orphan")


class TestRecord(Base):
    """A user's progress / notes / results for ONE test within ONE project."""

    __tablename__ = "test_records"
    __table_args__ = (
        UniqueConstraint("project_id", "standard_id", "test_id", name="uq_project_test"),
    )

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    directive_id = Column(String, nullable=False)  # LVD/EMC/RED
    standard_id = Column(String, nullable=False)
    test_id = Column(String, nullable=False)
    status = Column(String, default="pending")  # pending|in_progress|passed|failed|not_applicable
    lab = Column(String, default="")
    test_date = Column(String, default="")
    results_summary = Column(Text, default="")
    notes = Column(Text, default="")
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    project = relationship("Project", back_populates="test_records")
    attachments = relationship("TestAttachment", back_populates="test_record", cascade="all, delete-orphan")


class TestAttachment(Base):
    __tablename__ = "test_attachments"

    id = Column(Integer, primary_key=True)
    test_record_id = Column(Integer, ForeignKey("test_records.id"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    stored_path = Column(String, nullable=False)  # path relative to uploads/
    content_type = Column(String, default="")
    size_bytes = Column(Integer, default=0)
    uploaded_at = Column(DateTime, default=datetime.datetime.utcnow)

    test_record = relationship("TestRecord", back_populates="attachments")


# --------------------------------------------------------------------------- #
# Standards knowledge base (populated by seeds.py / importer.py)
# --------------------------------------------------------------------------- #
class Standard(Base):
    __tablename__ = "standards"

    id = Column(String, primary_key=True)  # e.g. EN_60335_2_9
    directive = Column(String, nullable=False, index=True)  # LVD|EMC|RED|...
    title = Column(String, nullable=False)
    full_title = Column(Text, default="")
    scope = Column(Text, default="")
    applies_under = Column(Text, default="")  # JSON condition string
    inherits_from = Column(String, nullable=True)  # reuse another standard's tests (Part 2 -> Part 1)
    source = Column(String, default="curated")  # curated|curated_part2|OJ_EU|UKCA|imported
    notes = Column(Text, default="")
    red_article = Column(String, nullable=True)
    date_of_effect = Column(String, nullable=True)      # when the standard became effective
    date_of_withdrawal = Column(String, nullable=True)   # when presumption of conformity ends
    replaced_by = Column(String, nullable=True)          # successor standard reference
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class StandardTest(Base):
    __tablename__ = "standard_tests"

    id = Column(Integer, primary_key=True)
    standard_id = Column(String, ForeignKey("standards.id"), nullable=False, index=True)
    test_id = Column(String, nullable=False)  # e.g. 60335_marking
    name = Column(String, nullable=False)
    description = Column(Text, default="")
    procedure = Column(Text, default="")  # step-by-step test rundown
    equipment = Column(Text, default="")  # JSON array of required equipment
    pass_criteria = Column(Text, default="")  # pass/fail acceptance criteria
    applies_under = Column(Text, default="")  # JSON condition string
    notes = Column(Text, default="")


class StandardRevision(Base):
    """A log entry recording when a standards list was imported."""

    __tablename__ = "standard_revisions"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    source = Column(String, nullable=False)
    imported_at = Column(DateTime, default=datetime.datetime.utcnow)
    count = Column(Integer, default=0)
    notes = Column(Text, default="")


# --------------------------------------------------------------------------- #
# Technical Construction File
# --------------------------------------------------------------------------- #
class TechFileItem(Base):
    """A section of the technical construction file for a project."""

    __tablename__ = "tech_file_items"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    section_key = Column(String, nullable=False)
    section_name = Column(String, nullable=False)
    description = Column(Text, default="")
    status = Column(String, default="pending")
    content = Column(Text, default="")
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    attachments = relationship("TechFileAttachment", back_populates="item", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("project_id", "section_key", name="uq_project_section"),
    )


class TechFileAttachment(Base):
    __tablename__ = "tech_file_attachments"

    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("tech_file_items.id"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    stored_path = Column(String, nullable=False)
    content_type = Column(String, default="")
    size_bytes = Column(Integer, default=0)
    uploaded_at = Column(DateTime, default=datetime.datetime.utcnow)

    item = relationship("TechFileItem", back_populates="attachments")
