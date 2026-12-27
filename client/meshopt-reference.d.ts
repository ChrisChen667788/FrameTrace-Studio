declare module "meshoptimizer/meshopt_decoder_reference.js" {
  export const MeshoptDecoder: Pick<
    typeof import("meshoptimizer").MeshoptDecoder,
    "decodeGltfBuffer"
  >;
}
