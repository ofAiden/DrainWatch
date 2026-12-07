# Photo datasets: can they be downloaded?

Checked on 2026-12-06. Nothing has been downloaded yet.

| Dataset | Downloadable? | Details |
|---|---|---|
| Zenodo culvert sets, record [7623641](https://zenodo.org/records/7623641) | **Yes** | Open access, CC BY 4.0. One zip, `Culvert_Visual_Blockage_Assessment_Datasets.zip`, 3.1 GB. Holds SIC (synthetic culvert images from a 3D model) and VHD (lab photos from a hydraulics flume). Neither is real field photos. |
| ICOB (Images of Culvert Openings and Blockage) | **No public copy found** | 929 real photos (487 clear, 442 blocked) from Wollongong City Council records, described in [Iqbal et al. 2021, Applied Sciences 11(16):7561](https://www.mdpi.com/2076-3417/11/16/7561). Not on Zenodo, and the paper has no data-availability link. The authors would have to be asked. |
| TACO (litter) | **Yes** | [github.com/pedropro/TACO](https://github.com/pedropro/TACO), MIT licence on the code. Annotations are in the repo, and its download script fetches the images from Flickr. Litter photos, not drains, so useful only as debris examples. |

## What this means

- Real blocked/clear culvert photos (ICOB) are not available without emailing the authors.
- The only openly downloadable culvert data is synthetic (SIC) and lab (VHD). A model trained on them must be reported as such, and its accuracy must not be presented as accuracy on San Diego curb inlets.
- None of the three sets shows curb inlets.

## First model (vision/train.py)

Frozen MobileNetV3 features with a logistic-regression head, trained on the Zenodo set. "Partially blocked" counts as blocked. Tests hold out whole capture sessions. Balanced accuracy (0.5 = guessing):

- VHD lab images, held-out sessions: 0.93 (0.90 to 0.95)
- SIC synthetic images, held-out sessions: 0.73 (0.64 to 0.90). Only 6 sessions, so the range is wide.
- Trained on synthetic, tested on lab: 0.53, close to guessing. Trained on lab, tested on synthetic: 0.74.

The model does poorly on images unlike the ones it was trained on, so expect it to do worse on real San Diego curb inlets than any number above. Do not use it to rank real drains until it is tested on real photos.
