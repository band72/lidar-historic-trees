[← README](../README.md) · [How it works](how-it-works.md) · [Outputs](outputs.md) · [Configuration](configuration.md) · **Sketches: finding the trunk** · [Troubleshooting](troubleshooting.md)

# Finding the trunk, in sketches

How the program strips away everything else until the trunk can be measured. The details and settings are in [How the measurement works](how-it-works.md).

**Try the rain yourself:** download [finding-the-trunk.html](sketches/finding-the-trunk.html) and open it in a browser. A slider changes the limb cutoff angle, and drops run down the tree.

## The idea: rain runs down a trunk and sideways along a limb

![A tree made of scan points with raindrops on it; limbs flatter than the cutoff angle of 65 degrees are greyed out](sketches/1-rain.png)

## Isolate one object at a time

![Three sketches: flatten the ground, keep only 1 to 4 m, group points into objects](sketches/2-isolate.png)

## Measure a circle at breast height

![Three sketches: fit the circle, start from the right ground, say how much of the trunk was seen](sketches/3-measure.png)

## Reject what only looks like a trunk

![Six sketches: filled shrubs, posts under a flat roof, lamp posts that just stop, walls that keep going, bare columns, broken shafts](sketches/4-reject.png)

## Give rejected objects a second try without their limbs

![Bars: at a 65 degree cutoff the rain filter removes 80 % of 30 degree limb points, 72 % at 45, 41 % at 60, and 2 % of a trunk leaning 20 degrees](sketches/5-second-try.png)

Off by default: `fit.rain_retry`, see [Limb removal](how-it-works.md#limb-removal-for-rejected-clusters).

## Limbs point back at the trunk

![Four tree plans from above: limbs turn 180, 144, 137.5 degrees or grow in opposite pairs](sketches/6-limbs.png)

An idea, not a feature: finding the centre from crossing limbs was tested and not built, and predicting limbs has not been tested.

## Large trees the rejects were hiding

![Real scan points of three rejected trunks, 96, 65 and 55 cm across, from the side and from above](sketches/7-found.png)

Such trunks are now kept as warnings: `fit.sparse_trunk_min_dbh`. They were judged by eye from their points, not measured in the field.

## What no filter can fix

![A low crown between the scanner and the trunk, so no point ever hits the trunk](sketches/8-limits.png)
