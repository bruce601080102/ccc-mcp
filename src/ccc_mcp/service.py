import threading

from .adapters.git import revision
from .adapters.storage import Store
from .adapters.usage import ClaudePlan
from .core.access import ProjectAccessHub
from .core.chat import ChatHub
from .core.configuration import ConfigurationHub
from .core.context import ContextHub
from .core.custom_roles import CustomRoleHub
from .core.directedit import DirectEditHub
from .core.experience import ExperienceHub
from .core.flow_engine import FlowHub
from .core.goal_orchestrator import GoalRunHub
from .core.goals import GoalHub
from .core.harness import HarnessHub
from .core.liveness import LivenessHub
from .core.phase_runner import PhaseHub
from .core.plain import PlainHub
from .core.project_bundle import ProjectBundleHub
from .core.role_bundle import RoleBundleHub
from .core.runtime_auto import RuntimeAutoHub
from .core.skill_access import SkillAccessHub
from .core.tasks import TaskHub
from .core.work import WorkHub
from .core.workspace import WorkspaceHub
from .infra.config import bridge_home


class CCCMCP(
    ExperienceHub, ConfigurationHub, WorkspaceHub, DirectEditHub, ProjectAccessHub, ContextHub, TaskHub,
    FlowHub, ProjectBundleHub, CustomRoleHub, RoleBundleHub, GoalHub, PhaseHub, GoalRunHub, WorkHub, RuntimeAutoHub,
    ChatHub, PlainHub, LivenessHub, HarnessHub, SkillAccessHub,
):
    """The same application service is used by CLI, MCP and independent workers."""

    def __init__(self, home=None):
        self.home = bridge_home(home)
        self.store = Store(self.home)
        self.claude_plan = ClaudePlan()
        # Tests and embedded callers can run workers in threads on this service.
        # OS file locks alone do not reliably distinguish threads on every platform.
        self._inprocess_worker_ids = set()
        self._inprocess_worker_lock = threading.Lock()

    git_revision = staticmethod(revision)
