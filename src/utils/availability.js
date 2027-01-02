export function platformStatusBadge(platformStatus) {
  if (!platformStatus) {
    return { label: 'Checking status', tone: 'neutral', title: 'Checking server availability…' };
  }
  switch (platformStatus.status) {
    case 'available':
      return {
        label: 'Download available',
        tone: 'success',
        title: platformStatus.message || 'Metadata and downloads are available.',
      };
    case 'metadata_only':
      return {
        label: 'Preview only',
        tone: 'warning',
        title: platformStatus.message || 'Official preview and video details are available; direct downloads are unavailable.',
      };
    case 'degraded':
      return {
        label: 'Limited availability',
        tone: 'warning',
        title: platformStatus.message || 'This platform has limited availability right now.',
      };
    case 'unavailable':
      return {
        label: 'Unavailable',
        tone: 'danger',
        title: platformStatus.message || 'This platform is currently unavailable.',
      };
    case 'offline':
      return {
        label: 'API offline',
        tone: 'danger',
        title: 'Could not reach the backend API.',
      };
    default:
      return {
        label: 'Unknown',
        tone: 'neutral',
        title: platformStatus.message || 'Availability status is unknown.',
      };
  }
}
