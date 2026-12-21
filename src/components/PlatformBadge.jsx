import { Instagram, Youtube } from 'lucide-react';

export default function PlatformBadge({ platform, label, small = false }) {
  const Icon = platform === 'instagram' ? Instagram : Youtube;
  return (
    <span className={`platform-badge platform-badge--${platform} ${small ? 'platform-badge--small' : ''}`}>
      <Icon size={small ? 13 : 15} />
      {label || (platform === 'instagram' ? 'Instagram' : 'YouTube')}
    </span>
  );
}
