// Адаптер ракурса: работает внутри iframe, исходники симулятора не меняет.
import { FpvCameraRig } from '/src/fpv/render/FpvCameraRig.ts';

let cameraRig;
const originalUpdate = FpvCameraRig.prototype.update;
const frontView = {
    offset: { x: 0, y: 3, z: 9 },
    lookAt: { x: 0, y: 0, z: 0 },
};

FpvCameraRig.prototype.update = function (...args) {
    cameraRig = this;
    return originalUpdate.apply(this, args);
};

window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.source !== parent) return;
    if (event.data?.type !== 'aeromancer.align-view') return;
    if (!cameraRig) return;

    cameraRig.setStartPose(frontView);
    cameraRig.setMode('orbit');
    cameraRig.restartPose();
});
