// @ts-check

/** @type {import('@quokkify/ci-plugin-api').Plugin} */
export const independent = {
  id: 'external',
  version: '1.0.0',
  apiMajor: 1,
  capabilities: [{
    type: 'reporter',
    id: 'external-json',
    accepts: 'example.count/v1',
    render: result => JSON.stringify(result.payload),
  }],
};
