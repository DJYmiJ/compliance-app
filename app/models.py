"""Pydantic models for product input and the compliance assessment report."""

from typing import Optional
from pydantic import BaseModel, Field


class ProductInput(BaseModel):
    """The product characteristics entered by the user."""

    product_name: str = "Untitled product"
    product_type: str = Field(..., description="e.g. it_equipment, household_appliance")
    power_source: str = Field(..., description="e.g. ac_mains, battery, usb_powered")
    specific_product: str = Field("", description="e.g. toaster -> selects EN 60335-2-9")
    # Voltage: AC or DC (mutually exclusive in the form)
    voltage_type: str = Field("ac", description="'ac' or 'dc' — mutually exclusive")
    ac_voltage: Optional[float] = Field(None, description="Device rated AC supply voltage (V)")
    dc_voltage: Optional[float] = Field(None, description="Device rated DC supply voltage (V)")
    max_power_w: Optional[float] = Field(None, description="Maximum power consumption (W)")
    frequency_hz: Optional[str] = Field(None, description="Rated mains frequency (e.g. '50', '60', '50/60')")
    # Granular classification
    equipment_class: str = Field("unknown", description="class_1|class_2|class_3|unknown")
    intended_user: str = Field("consumer", description="consumer|professional|industrial")
    moving_parts_power: str = Field("none", description="none|electric_motor|pneumatic|human_assist")
    has_heating_elements: bool = False
    outdoor_rated: bool = False
    rohs_category: str = Field("unknown", description="RoHS Annex I category, or exempt_* if excluded")
    max_internal_frequency_mhz: Optional[float] = Field(None, description="Highest internal clock frequency (MHz) for EMC emission range")
    # Existing fields
    wireless_technologies: list[str] = Field(default_factory=list)
    environment: str = "residential"
    wired_signal_ports: bool = Field(True, description="Has wired signal ports that can connect cables > 3 m")
    body_worn: bool = False
    has_battery: bool = False
    battery_type: str = Field("", description="portable|lmt|ev|industrial|sli")
    battery_capacity_kwh: Optional[float] = Field(None, description="Battery capacity in kWh")
    packaging_type: str = Field("", description="primary|secondary|transport")
    packaging_material: str = Field("", description="plastic|cardboard|wood|metal|glass|composite")
    has_digital_elements: bool = Field(False, description="Product contains digital elements (software, network connectivity, IoT) under CRA")
    has_network_connection: bool = Field(False, description="Connects directly or indirectly to a network (Internet, local LAN, cloud)")
    contains_ai_system: bool = Field(False, description="Incorporates an AI model or machine learning component")
    ai_risk_tier: str = Field("none", description="none|gpa|high_risk|prohibited")
    notes: Optional[str] = None


class TestResult(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    procedure: Optional[str] = None
    equipment: list[str] = Field(default_factory=list)
    pass_criteria: Optional[str] = None
    notes: Optional[str] = None


class StandardResult(BaseModel):
    id: str
    title: str
    full_title: Optional[str] = None
    scope: Optional[str] = None
    note: Optional[str] = None
    inherits_from: Optional[str] = None
    red_article: Optional[str] = None
    tests: list[TestResult] = Field(default_factory=list)


class DirectiveResult(BaseModel):
    id: str
    name: str
    ce_ref: Optional[str] = None
    ukca_ref: Optional[str] = None
    summary: Optional[str] = None
    reason: Optional[str] = None
    conformity: dict = Field(default_factory=dict)
    standards: list[StandardResult] = Field(default_factory=list)


class ReportSummary(BaseModel):
    directives_applicable: int = 0
    directives_not_applicable: int = 0
    standards_total: int = 0
    tests_total: int = 0


class ProductReport(BaseModel):
    product: ProductInput
    derived: dict
    applicable_directives: list[DirectiveResult] = Field(default_factory=list)
    not_applicable_directives: list[DirectiveResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: ReportSummary = Field(default_factory=ReportSummary)
