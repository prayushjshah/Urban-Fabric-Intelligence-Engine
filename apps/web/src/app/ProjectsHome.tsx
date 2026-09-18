import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router';
import { api, ApiError, type Project } from '@/api';
import {
  CompanyMark,
  EmptyState,
  ErrorNotice,
  PrimaryButton,
  RovingGroup,
} from '@/design-system/components';
import { mockProjectStep } from '@/journey/store';
import { FabricThumb } from '@/steps/shared/FabricThumb';
import { projectKeys, useProjects } from './queries';

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
function ago(iso: string | undefined): string {
  if (!iso) return '';
  const minutes = Math.round((new Date(iso).getTime() - Date.now()) / 60_000);
  if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute');
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return relative.format(hours, 'hour');
  return relative.format(Math.round(hours / 24), 'day');
}

function ProjectCard({ project }: { project: Project }) {
  const step = mockProjectStep(project.id);
  return (
    <Link
      to={step ? `/project/${project.id}/${step}` : `/project/${project.id}`}
      className="project-card"
      data-roving-item=""
    >
      <FabricThumb seed={project.id} className="project-card__thumb" />
      <span className="project-card__body">
        <span className="project-card__name">{project.name}</span>
        <span className="project-card__meta">
          {project.status_label ? `${project.status_label} · ` : ''}
          {ago(project.updated_at ?? project.created_at)}
        </span>
      </span>
    </Link>
  );
}

/**
 * Projects home (budget 2 + chrome): project cards + primary "New project", plus a quiet
 * "Explore cities" link that uses a chrome slot the home leaves free (ui-disclosure.md).
 */
export function ProjectsHome() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const projects = useProjects();

  const create = useMutation({
    mutationFn: () => api.createProject({ name: 'Untitled project' }),
    onSuccess: async (project) => {
      await queryClient.invalidateQueries({ queryKey: projectKeys.all });
      navigate(`/project/${project.id}/describe`);
    },
  });

  const newProject = (
    <PrimaryButton busy={create.isPending} onClick={() => create.mutate()}>
      New project
    </PrimaryButton>
  );

  return (
    <main className="surface surface--home" data-surface="" aria-labelledby="home-title">
      <div className="surface__content surface__content--wide">
        <h1 id="home-title" className="page-title">
          Projects
        </h1>
        {projects.isError ? (
          <ErrorNotice
            title="We couldn't load your projects."
            message="Check your connection, then reload the page."
          />
        ) : null}
        {create.isError ? (
          <ErrorNotice
            title="The project wasn't created."
            message={
              create.error instanceof ApiError
                ? create.error.problem.message
                : 'Try again in a moment.'
            }
          />
        ) : null}
        {projects.isPending ? (
          <p className="muted" role="status">
            Loading projects…
          </p>
        ) : projects.data && projects.data.length > 0 ? (
          <RovingGroup label="Your projects" className="project-grid">
            {projects.data.map((p) => (
              <ProjectCard key={p.id} project={p} />
            ))}
          </RovingGroup>
        ) : projects.data ? (
          <EmptyState
            message="Start your first district by describing the place you want."
            action={newProject}
          />
        ) : null}
      </div>
      <footer className="surface__actions">
        {/* Quiet company colophon — text only, never a control. */}
        <p className="colophon">
          Pingala <span className="colophon__by">by</span> <CompanyMark height={15} />
        </p>
        <div className="surface__secondary">
          {/* One quiet click into the precedent explorer (US5); never a second primary. */}
          <Link to="/explore" className="ds-button ds-button--quiet ds-button--md home-explore">
            Explore cities
          </Link>
          {projects.data && projects.data.length > 0 ? newProject : null}
        </div>
      </footer>
    </main>
  );
}
