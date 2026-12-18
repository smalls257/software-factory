import React from 'react';
import { displayImageName, isTemplateImage, templateExplanation } from './containerImages';

const ImageRow: React.FC<{ image: string }> = ({ image }) => {
  const template = isTemplateImage(image);
  const registry = image.startsWith('ghcr.io/') ? 'ghcr.io (App installation auth)' : 'local Docker daemon';
  return (
    <tr>
      <td className="mono">{displayImageName(image)}</td>
      <td>{registry}</td>
      <td>
        <span className={`pill mono ${template ? 'pill--accent' : 'pill--project'}`} title={template ? templateExplanation(image) : undefined}>
          {template ? 'per-project template' : 'declared'}
        </span>
        {template && <div className="registry-hint">{templateExplanation(image)}</div>}
      </td>
    </tr>
  );
};

export const DeclaredImagesTable: React.FC<{ images: string[] }> = ({ images }) => (
  <div className="card-list">
    <div className="registry-card-head"><strong>Declared Agent Images ({images.length})</strong></div>
    <table className="table-clean">
      <thead><tr><th>Container Image</th><th>Registry</th><th>Status</th></tr></thead>
      <tbody>{images.map((image) => <ImageRow key={image} image={image} />)}</tbody>
    </table>
  </div>
);
